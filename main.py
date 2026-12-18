"""
NCAAM Model: run this file (PyCharm: right-click > Run 'main').

Each run:
  1. grades earlier picks with ESPN final scores,
  2. downloads ESPN BPI ratings (or uses the saved copy), the ESPN schedule, sportsbook lines
     (ESPN/DraftKings + The Odds API) and prediction-market prices
     (Kalshi, Polymarket),
  3. runs the model, logs the picks, and updates output/NCAAM_Dashboard.xlsx
     (Today, Success Rate, History, Full Slate, Odds by Book, Ratings).

To have it run by itself every day, run setup_daily_tasks.py once.

Options (PyCharm: Run > Edit Configurations > Parameters):
  --date 2026-11-14     run a different date (also: today, tomorrow, yesterday)
  --legacy              reproduce the v5.1 spreadsheet math exactly
  --ratings-file PATH   use a ratings CSV you saved instead of downloading
  --grade-only          only grade past picks and refresh the record
  --no-log              do not save picks to the history file
  --scheduled           used by the daily task: writes output to a log file
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import config  # noqa: E402
import espn, markets, odds_api, report, torvik, tracker, web  # noqa: E402

# Optional add-on modules: if one is missing from the repo (e.g. an upload that
# didn't include it), the run continues without that feature and the page says
# which file to upload, instead of the whole run failing.
MISSING_MODULES = []
try:
    import gamelog  # noqa: E402
except ImportError:
    gamelog = None
    MISSING_MODULES.append("gamelog.py")
try:
    import results as season_results  # noqa: E402
except ImportError:
    season_results = None
    MISSING_MODULES.append("results.py")
from model import build_rows, run_model  # noqa: E402
from names import TeamMatcher  # noqa: E402

VERSION = "2026-11-25.1"
CODE_FILES = ("backtest", "config", "profiles", "espn", "gamelog", "results", "markets", "model", "names", "odds_api", "players", "report", "torvik", "tracker", "web")


def code_check() -> tuple[str, list[str]]:
    """Every .py file carries a VERSION. List any that are older than main.py
    (a file that didn't get replaced during an upload)."""
    import importlib
    stale = []
    for name in CODE_FILES:
        try:
            v = getattr(importlib.import_module(name), "VERSION", "old")
        except Exception:
            v = "missing"
        if v != VERSION:
            stale.append(f"{name}.py ({v})")
    return VERSION, stale


DATA = ROOT / "data"
OUTPUT = ROOT / "output"
LOGS = OUTPUT / "logs"
HISTORY = DATA / "pick_history.csv"
DATASET = DATA / "model_dataset.csv"
ALIASES = ROOT / "team_aliases.csv" if (ROOT / "team_aliases.csv").exists() else DATA / "team_aliases.csv"
DASHBOARD = OUTPUT / "NCAAM_Dashboard.xlsx"
DOCS = ROOT / "docs"  # GitHub Pages site


def parse_day(text: str) -> date:
    t = text.strip().lower()
    if t == "today":
        return date.today()
    if t == "tomorrow":
        return date.today() + timedelta(days=1)
    if t == "yesterday":
        return date.today() - timedelta(days=1)
    return date.fromisoformat(text)


def open_file(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
    except Exception:
        pass


def start_log_file() -> Path:
    LOGS.mkdir(parents=True, exist_ok=True)
    for old in sorted(LOGS.glob("run_*.log"))[:-60]:
        old.unlink(missing_ok=True)
    path = LOGS / f"run_{datetime.now():%Y-%m-%d_%H%M}.log"
    f = open(path, "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f
    return path


ODDS_KEYS = ("books", "spread", "fav_abbr", "line_text", "provider", "ml_home", "ml_away",
             "spread_price_home", "spread_price_away", "over_under", "cons_home_line",
             "best_home_line", "best_away_line", "n_books", "book_home_prob")


def closing_odds_snapshot(games: list, day) -> int:
    """Save every pregame game's odds (all books) to data/odds/odds_DATE.json on
    each run. Once a game tips off, its live odds are ignored, so the last saved
    pregame odds (the closing line) are put back for the Odds by Book tab and
    the board. Returns how many started games were restored."""
    import json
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
    path.write_text(json.dumps(snap, default=str), encoding="utf-8")
    return restored


def restore_pregame_lines(games: list, day) -> int:
    """For games that have tipped off, use the line from the logged Edge pick
    (made before the game) instead of any live odds."""
    hist = tracker.load(HISTORY)
    if hist.empty:
        return 0
    logged = {}
    for _, r in hist[(hist["pick_type"] == "Edge")].iterrows():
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
        for col, key in (("Edge Size", "edge"), ("Cover %", "cover_prob"), ("Confidence", "confidence")):
            v = r.get(key)
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                results.at[i, col] = v
        results.at[i, "_edge_side"] = r["pick_side"]
        results.at[i, "_t1_line"] = line if r["pick_side"] == "T1" else -line
    return results


def save_workbook(fn, path: Path, notes: list[str]) -> Path | None:
    try:
        return fn(path)
    except PermissionError:
        alt = path.with_name(f"{path.stem} ({datetime.now():%H%M}){path.suffix}")
        notes.append(f"{path.name} was open in Excel, so this update was saved as {alt.name}")
        print(f"  {path.name} is open in Excel; saved {alt.name} instead.")
        return fn(alt)


def run(args) -> int:
    if args.legacy:
        config.LEGACY_EXCEL_MODE = True
    for d in (DATA, OUTPUT, OUTPUT / "daily", DATA / "slates"):
        d.mkdir(parents=True, exist_ok=True)
    day = parse_day(args.date)
    notes = [f"Run started {datetime.now():%Y-%m-%d %H:%M}"]
    ver, stale = code_check()
    if MISSING_MODULES:
        msg = f"MISSING FILES (upload these to the repo): {', '.join(MISSING_MODULES)}"
        print(f"\nWARNING: {msg}\n")
        notes.append(msg)
    if stale:
        msg = f"OUT OF DATE FILES (re-upload these): {', '.join(stale)}"
        print(f"\nWARNING: {msg}\n")
        notes.append(msg)
    notes.append(f"Code version {ver}" + ("" if stale else " (all files current)"))

    track_from = getattr(config, "TRACK_FROM", "2026-11-07")
    voided = tracker.void_before(HISTORY, track_from)
    if voided:
        notes.append(f"Voided {voided} pick(s) dated before {track_from} (kept in data/pick_history_voided.csv)")
    notes.append(f"Tracking picks from {track_from}")

    print("Grading earlier picks...")
    n = tracker.grade(HISTORY)
    print(f"  {n} pick(s) graded.")
    notes.append(f"Graded {n} pick(s)")
    try:
        gd = gamelog.grade(DATASET) if gamelog else 0
        if gd:
            notes.append(f"Research dataset: {gd} game(s) finalized")
    except Exception as e:
        notes.append(f"Research dataset grading skipped ({e.__class__.__name__})")
    try:
        rl = tracker.relabel_edge_picks(HISTORY)
        if rl:
            notes.append(f"Re-scored {rl} Edge pick(s) with the current confidence rules")
    except Exception as e:
        notes.append(f"Confidence re-score skipped ({e.__class__.__name__})")

    print(f"Downloading team ratings (season {torvik.season_for(day)})...")
    try:
        ratings = torvik.load_ratings(day, DATA, args.ratings_file)
    except Exception as e:
        print(f"\nERROR loading ratings: {e}")
        return 1
    src = ratings.attrs.get("source", "ESPN BPI")
    skipped = ratings.attrs.get("skipped", [])
    if src.startswith("ESPN BPI") and not args.ratings_file and season_results is not None:
        print("Applying this season's game results...")
        try:
            ratings, how = season_results.update(ratings, DATA, torvik.season_for(day))
            src = f"{src} + this season's results ({how})"
            print(f"  {how}")
        except Exception as e:
            src = f"{src} (results adjustment skipped: {e.__class__.__name__}: {e})"
    if not args.ratings_file:
        # ESPN's current BPI drives the projected margin; fetched fresh every run.
        now, bpi_note = torvik.espn_bpi_now(torvik.season_for(day), ratings)
        if now is not None:
            ratings = torvik.attach_espn_now(ratings, now)
        else:
            notes.append(bpi_note)   # only shown when ESPN's current BPI couldn't be fetched
        if src.startswith("ESPN BPI"):
            ratings[[c for c in torvik.RATING_COLS if c in ratings]].to_csv(
                DATA / f"ratings_{torvik.season_for(day)}_{date.today():%Y-%m-%d}.csv", index=False)
    ratings.attrs["source"], ratings.attrs["skipped"] = src, skipped
    print(f"  {len(ratings)} teams from {src}.")
    notes.append(f"Ratings: {len(ratings)} teams from {src}")
    for err in ratings.attrs.get("skipped", []):
        notes.append(f"Ratings source skipped: {err}")

    games, results, rows = [], pd.DataFrame(), []
    player_log, log_msg = None, ""
    if not args.grade_only:
        print(f"Downloading ESPN schedule for {day:%Y-%m-%d}...")
        try:
            games = espn.get_games(day)
        except Exception as e:
            print(f"\nERROR loading ESPN schedule: {e}")
            return 1
        print(f"  {len(games)} games.")
        notes.append(f"ESPN: {len(games)} games, {sum(g.get('spread') is not None for g in games)} with a DraftKings line")

        if games:
            print("Downloading sportsbook lines...")
            try:
                events, msg = odds_api.fetch(ROOT)
                odds_api.attach(games, events)
            except Exception as e:
                msg = f"The Odds API: unavailable ({e.__class__.__name__}: {e})"
                for g in games:
                    odds_api.summarize(g)
            print(f"  {msg}")
            notes.append(msg)

            kept = closing_odds_snapshot(games, day)
            if kept:
                notes.append(f"Started games: {kept} shown with their closing (last pregame) odds")

            restored = restore_pregame_lines(games, day)
            if restored:
                notes.append(f"Started games: {restored} kept their pregame line (live odds ignored)")

            matcher = TeamMatcher(ratings["team"].tolist(), ALIASES)
            pre = {r["game_id"]: r for r in build_rows(games, matcher)}
            print("Downloading prediction markets...")
            entries, msgs = markets.fetch_all()
            markets.attach(games, pre, entries)
            for m in msgs:
                print(f"  {m}")
            notes += msgs

            rows = build_rows(games, matcher)
            try:
                import players
                print("Updating box scores, player availability and possession profiles...")
                player_log, log_msg = players.update_log(DATA, torvik.season_for(day))
                n_pe = players.attach_features(rows, player_log, day)
                notes.append(f"Possession profiles: {n_pe} of {len(rows)} games rated (teams need 4+ games)")
            except Exception as e:
                notes.append(f"Possession profiles skipped ({e.__class__.__name__}: {e}); every pick is Low")
            results = run_model(rows, ratings)
            results = keep_logged_picks(results, games)
            try:
                if gamelog is None:
                    raise RuntimeError("gamelog.py missing")
                gu = gamelog.update(DATASET, results, games, day, src)
                notes.append(f"Research dataset: {gu} pregame game(s) recorded")
            except Exception as e:
                notes.append(f"Research dataset update skipped ({e.__class__.__name__}: {e})")

            if matcher.unmatched:
                print("\nTeams not in the ESPN ratings (usually non-D1 opponents; those games are skipped).")
                print("If one IS a D1 team, add it to data/team_aliases.csv:")
                for name in sorted(matcher.unmatched):
                    print(f"   - {name}")

            if not args.no_log and day >= date.today():
                added = tracker.log_picks(results, day, HISTORY)
                print(f"\n{added} pick(s) logged for games that haven't started.")
                notes.append(f"Logged {added} pick(s)")

            report._public(results).to_csv(DATA / "slates" / f"slate_{day:%Y-%m-%d}.csv", index=False)

    try:
        import players
        print("Updating box scores and player availability...")
        msg = players.run(DATA, DATASET, torvik.season_for(day), games,
                          st=player_log, log_msg=log_msg) if player_log else \
            players.run(DATA, DATASET, torvik.season_for(day), games)
        print(f"  {msg}")
        notes.append(msg)
    except Exception as e:
        notes.append(f"Player availability skipped ({e.__class__.__name__}: {e})")

    bt = None
    try:
        import backtest
        bt = backtest.run(DATASET)
        hi = bt["tiers"].get("High", {})
        notes.append(f"Backtest ({bt['games']} graded games): High {hi.get('w', 0)}-{hi.get('l', 0)}"
                     f" ({(hi.get('rate') or 0):.1%}), target {bt['target']:.0%}: {'PASS' if bt['passed'] else 'BELOW TARGET'}")
    except Exception as e:
        notes.append(f"Backtest skipped ({e.__class__.__name__}: {e})")

    record = tracker.record_summary(HISTORY)
    trend = tracker.daily_trend(HISTORY, "Edge")
    report.print_console(results, day, record, notes[1:] if args.scheduled else [])

    history = tracker.load(HISTORY)

    def build(p):
        return report.write_dashboard(p, day, results, rows, ratings, history, record, trend, notes)

    saved = save_workbook(build, DASHBOARD, notes)
    if not results.empty and day >= date.today() - timedelta(days=1):
        save_workbook(build, OUTPUT / "daily" / f"NCAAM_Model_{day:%Y-%m-%d}.xlsx", notes)
    print(f"Dashboard saved: {saved}")

    if config.WEB_DASHBOARD:
        import shutil
        payload = web.build_payload(day, results, record, trend, history, games, rows, ratings,
                                    src, DATA, notes, backtest=bt)
        page = web.write_site(DOCS, payload)
        if saved:
            shutil.copyfile(saved, DOCS / "NCAAM_Dashboard.xlsx")
        if HISTORY.exists():
            shutil.copyfile(HISTORY, DOCS / "pick_history.csv")
        print(f"Web dashboard saved: {page}")
    if config.OPEN_REPORT_WHEN_DONE and not args.scheduled and saved:
        open_file(saved)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="NCAAM betting model")
    ap.add_argument("--date", default="today")
    ap.add_argument("--legacy", action="store_true")
    ap.add_argument("--ratings-file")
    ap.add_argument("--grade-only", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--scheduled", action="store_true")
    args = ap.parse_args(argv)
    if args.scheduled:
        start_log_file()
    try:
        return run(args)
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        if args.scheduled:
            sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
