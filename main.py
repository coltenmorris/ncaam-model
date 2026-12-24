"""NCAAM model: run this file.

Each run:
  1. grades earlier picks with ESPN final scores,
  2. downloads box scores for finished games and ESPN's BPI ratings,
  3. downloads the schedule, sportsbook lines and prediction-market prices,
  4. picks a side and a confidence tier for every game with a line,
  5. builds the site in docs/ (GitHub Actions publishes it).

Options:
  --date 2026-11-14   run a different date (also: today, tomorrow, yesterday)
  --grade-only        only grade past picks and rebuild the site
  --no-log            don't save picks
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

import config
import espn
import gamelog
import markets
import odds_api
import players
import ratings as team_ratings
import report
import tracker
import web
from model import build_rows, run_model
from names import TeamMatcher

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"          # the website; built by each run, not saved in the repo
HISTORY = DATA / "pick_history.csv"
DATASET = DATA / "model_dataset.csv"


def parse_day(text: str) -> date:
    t = text.strip().lower()
    offsets = {"today": 0, "tomorrow": 1, "yesterday": -1}
    return date.today() + timedelta(days=offsets[t]) if t in offsets else date.fromisoformat(t)


ODDS_KEYS = ("books", "spread", "fav_abbr", "line_text", "provider", "ml_home", "ml_away",
             "spread_price_home", "spread_price_away", "over_under", "cons_home_line",
             "best_home_line", "best_away_line", "n_books", "book_home_prob")


def closing_odds_snapshot(games: list, day) -> int:
    """Save every pregame game's odds (all books) to data/odds/odds_DATE.json on
    each run. Once a game tips off, its live odds are ignored, so the last saved
    pregame odds (the closing line) are put back for the Odds by Book tab and
    the board. Returns how many started games were restored."""
    folder = DATA / "odds"
    folder.mkdir(exist_ok=True)
    path = folder / f"odds_{day:%Y-%m-%d}.json"
    try:
        snap = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        snap = {}
    restored = 0
    for g in games:
        gid = g["game_id"]
        if espn.is_pregame(g):
            if g.get("books") or g.get("spread") is not None:
                snap[gid] = {k: g.get(k) for k in ODDS_KEYS}
                snap[gid]["saved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        elif gid in snap:
            saved = snap[gid]
            for k in ODDS_KEYS:
                if saved.get(k) is not None:
                    g[k] = saved[k]
            g["closing_snapshot"] = saved.get("saved_at") or True
            restored += 1
    if snap:
        path.write_text(json.dumps(snap, default=str), encoding="utf-8")
    return restored


def restore_pregame_lines(games: list, day) -> int:
    """For games that have tipped off, use the line from the logged Edge pick
    (made before the game) instead of any live odds."""
    hist = tracker.load(HISTORY)
    if hist.empty:
        return 0
    logged = {}
    for _, r in hist.iterrows():
        line = r.get("pick_line")
        if line is None or pd.isna(line) or r.get("pick_side") not in ("T1", "T2"):
            continue
        home = -float(line) if r["pick_side"] == "T1" else float(line)
        logged[str(r["game_id"])] = (home, r.get("line_source"), r)
    n = 0
    for g in games:
        if not espn.is_pregame(g) and g["game_id"] in logged:
            g["pregame_home_line"], src, g["logged_pick"] = logged[g["game_id"]]
            g["pregame_source"] = f"Pregame: {src}" if isinstance(src, str) and src else "Pregame line (logged)"
            n += 1
    return n


def keep_logged_picks(results, games):
    """Started games show exactly the Edge pick that was logged before tip-off
    (same pick, line, edge and confidence as the Live and History tabs)."""
    picks = {g["game_id"]: g["logged_pick"] for g in games if g.get("logged_pick") is not None}
    if results.empty or not picks:
        return results
    for i, gid in results["game_id"].items():
        r = picks.get(str(gid))
        if r is None:
            continue
        line = float(r["pick_line"])
        results.at[i, "Edge Pick"] = f"{r['pick_team']} {'PK' if line == 0 else format(line, '+g')}"
        for col, key in (("Edge Size", "edge"), ("Confidence", "confidence")):
            v = r.get(key)
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                results.at[i, col] = v
        results.at[i, "_edge_side"] = r["pick_side"]
        results.at[i, "_t1_line"] = line if r["pick_side"] == "T1" else -line
    return results


def next_slate(day: date, matcher: TeamMatcher) -> tuple[date, list]:
    """The day's games. When none are between two rated (Division I) teams, as
    in holiday breaks, use the next day that has one."""
    first = []
    for i in range(config.NEXT_SLATE_DAYS + 1):
        d = day + timedelta(days=i)
        games = espn.get_games(d)
        if any(r["t1"] and r["t2"] for r in build_rows(games, matcher)):
            return d, games
        first = first if i else games
    return day, first


def run(args) -> int:
    today = date.today()
    day = parse_day(args.date)
    season = team_ratings.season_for(day)
    notes = [f"Run started {datetime.now():%Y-%m-%d %H:%M}"]

    def note(text):
        print(f"  {text}")
        notes.append(text)

    def step(label, fn, *a, **k):
        """Run a step that the rest can do without; report it if it fails."""
        try:
            return fn(*a, **k)
        except Exception as e:
            traceback.print_exc()
            note(f"{label} skipped ({e.__class__.__name__}: {e})")
            return None

    voided = tracker.void_before(HISTORY, config.TRACK_FROM)
    if voided:
        note(f"Moved {voided} pick(s) dated before {config.TRACK_FROM} to pick_history_voided.csv")
    note(f"Graded {tracker.grade(HISTORY)} pick(s)")
    step("Research dataset grading", gamelog.grade, DATASET)

    log, msg = players.update_log(DATA, season)
    note(msg)
    ratings, source, problem = team_ratings.load(DATA, log, today, season)
    note(f"Ratings: {source}")
    if problem:
        note(problem)

    games, results, rows = [], pd.DataFrame(), []
    matcher = TeamMatcher(ratings["team"].tolist())
    if not args.grade_only:
        day, games = next_slate(day, matcher)
        note(f"ESPN: {len(games)} games on {day:%Y-%m-%d}")
    if games:
        if any(espn.is_pregame(g) for g in games):
            events = []
            try:
                events, msg = odds_api.fetch(ROOT)
            except Exception as e:
                msg = f"The Odds API: unavailable ({e.__class__.__name__})"   # never print the URL: it has the key
            note(msg + (odds_api.attach(games, events, day) if events else ""))
        kept = closing_odds_snapshot(games, day)
        if kept:
            note(f"{kept} started game(s) shown with their last pregame odds")
        restore_pregame_lines(games, day)

        entries, msgs = markets.fetch_all()
        for m in msgs:
            note(m)
        markets.attach(games, {r["game_id"]: r for r in build_rows(games, matcher)}, entries)

        rows = build_rows(games, matcher)
        rated = step("Possession edge", players.attach_features, rows, log, day)
        lined = sum(r["spread"] is not None for r in rows)
        note(f"Possession edge: {rated or 0} of {lined} games with a line (teams need 4+ games)")
        results = keep_logged_picks(run_model(rows, ratings), games)
        step("Research dataset update", gamelog.update, DATASET, results, games, day, source)
        if not args.no_log and day >= today:
            note(f"Logged {tracker.log_picks(results, day, HISTORY)} pick(s)")

    msg = step("Player availability", players.run, DATA, DATASET, season, games, st=log)
    if msg:
        note(msg)

    history = tracker.load(HISTORY)
    note(tracker.record_text(history))

    DOCS.mkdir(exist_ok=True)
    step("Excel file", report.write_excel, DOCS / "NCAAM_Dashboard.xlsx", day, results, rows, ratings, history, notes)
    week_ago = (today - timedelta(days=7)).isoformat()
    before, _ = team_ratings.learn(team_ratings.starting_point(DATA, season, None, today), log, week_ago)
    web.write_site(DOCS, web.build_payload(day, results, history, games, rows, ratings, source, notes,
                                           lines=gamelog.line_info(DATASET), before=before, before_date=week_ago))
    if HISTORY.exists():
        shutil.copyfile(HISTORY, DOCS / "pick_history.csv")
    print(f"Site built: {DOCS / 'index.html'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="NCAAM betting model")
    ap.add_argument("--date", default="today")
    ap.add_argument("--grade-only", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    return run(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())
