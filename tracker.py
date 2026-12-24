"""Pick log and automatic grading (data/pick_history.csv).

One pick per game with a line, graded against the spread: W, L, P (push) or
NR (no result). Model and Market picks were retired on 2026-12-25; their
records are in data/pick_history_retired.csv."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

import config
import espn

COLUMNS = [
    "date", "start", "game_id", "pick_type", "t1", "t2", "pick_team", "pick_side", "pick_line",
    "line_source", "confidence", "edge", "model_prob",
    "result", "t1_score", "t2_score", "logged_at", "graded_on", "confidence_logged",
]
NUMERIC = ("pick_line", "edge", "model_prob", "t1_score", "t2_score")


def load(path: Path) -> pd.DataFrame:
    if path.exists():
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        for c in COLUMNS:
            if c not in df.columns:
                df[c] = ""
        df = df[COLUMNS].astype(object)
        for c in NUMERIC:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        return df.replace({"": None})
    return pd.DataFrame(columns=COLUMNS)


def save(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False)


def _pending(df: pd.DataFrame) -> pd.Series:
    return df["result"].isna() | df["result"].astype(str).str.strip().isin(["", "nan", "None"])


def _v(x):
    """None for NaN / NaT / missing, else the value."""
    try:
        return None if x is None or (not isinstance(x, str) and pd.isna(x)) else x
    except (TypeError, ValueError):
        return x


def _started(start, now) -> bool:
    start = _v(start)
    if start is None:
        return False
    if isinstance(start, str):
        try:
            start = datetime.fromisoformat(start)
        except ValueError:
            return False
    return start <= now


def log_picks(results: pd.DataFrame, day: date, path: Path) -> int:
    """Save picks for games that haven't tipped off yet. Re-running the same day
    replaces those games' ungraded picks, so the latest pre-game line counts."""
    hist = load(path)
    now = datetime.now(timezone.utc).astimezone()
    new = []
    if "_t1_line" not in results:
        return 0
    for _, r in results.iterrows():
        if _started(r.get("_start"), now):
            continue
        r = {k: _v(v) for k, v in r.items()}
        t1_line = r.get("_t1_line")
        p = r.get("Model T1 Win%")
        side = r.get("_edge_side")
        if t1_line is None or not side:
            continue
        new.append({
            "date": day.isoformat(),
            "start": pd.Timestamp(r["_start"]).isoformat() if r.get("_start") is not None else None,
            "game_id": str(r["game_id"]), "pick_type": "Edge", "t1": r["T1 Team"], "t2": r["T2 Team"],
            "pick_team": r["T1 Team"] if side == "T1" else r["T2 Team"], "pick_side": side,
            "pick_line": t1_line if side == "T1" else -t1_line, "line_source": r.get("Line Source"),
            "confidence": r.get("Confidence", ""), "edge": round(float(r["_edge"]), 2),
            "model_prob": round(p if side == "T1" else 1 - p, 4),
            "logged_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        })

    new_df = pd.DataFrame(new, columns=COLUMNS)
    if not hist.empty:
        # only replace a pick when there is a new one: if the odds are down for
        # a run, the picks already saved have to stay
        done = set(hist.loc[~_pending(hist), "game_id"])
        new_df = new_df[~new_df["game_id"].isin(done)]
        hist = hist[~(_pending(hist) & hist["game_id"].isin(set(new_df["game_id"])))]
    frames = [f for f in (hist, new_df) if not f.empty]
    save(pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS), path)
    return len(new_df)


def grade_result(pick_side, pick_line, t1_score, t2_score) -> str:
    mine, theirs = (t1_score, t2_score) if pick_side == "T1" else (t2_score, t1_score)
    margin = mine - theirs + (0 if pick_line is None or pd.isna(pick_line) else float(pick_line))
    return "W" if margin > 0 else "P" if margin == 0 else "L"


def grade(path: Path, today: date | None = None, fetch=espn.get_games) -> int:
    today = today or date.today()
    hist = load(path)
    if hist.empty:
        return 0
    pend = hist[_pending(hist)]
    graded = 0
    for d in sorted(pend["date"].unique()):
        day = date.fromisoformat(d)
        if day > today:
            continue
        try:
            games = {g["game_id"]: g for g in fetch(day)}
        except Exception as e:
            print(f"  Scoreboard for {d} unavailable ({e}); looking games up one by one")
            games = {}
        for idx in pend.index[pend["date"] == d]:
            gid = str(hist.at[idx, "game_id"])
            g = games.get(gid)
            if g is None or (not g["completed"] and day < today):
                try:
                    g = espn.get_game_result(gid) or g   # look the game up directly
                    if g:
                        games[gid] = g
                except Exception:
                    pass
            if g and g["completed"] and g["away"]["score"] is not None and g["home"]["score"] is not None:
                s1, s2 = g["away"]["score"], g["home"]["score"]
                hist.at[idx, "t1_score"], hist.at[idx, "t2_score"] = s1, s2
                hist.at[idx, "result"] = grade_result(hist.at[idx, "pick_side"], hist.at[idx, "pick_line"], s1, s2)
                hist.at[idx, "graded_on"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                graded += 1
            elif day < today - timedelta(days=3):
                hist.at[idx, "result"] = "NR"
                hist.at[idx, "graded_on"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    save(hist, path)
    return graded


# --------------------------------------------------------------------- summaries
def tier_record(hist: pd.DataFrame) -> pd.DataFrame:
    """Record by confidence tier: since the rules were set, and all season."""
    done = hist[hist["result"].isin(["W", "L", "P"])]
    rows = []
    for tier in ("High", "Medium", "Low"):
        t = done[done["confidence"] == tier]
        for label, sub in ((f"Since {config.RULES_SET_ON}", t[t["date"].astype(str) > config.RULES_SET_ON]),
                           ("All season (includes games used to set the rules)", t)):
            w, l, p = (int((sub["result"] == x).sum()) for x in "WLP")
            rows.append({"Confidence": tier, "Period": label, "W": w, "L": l, "P": p,
                         "Success Rate": w / (w + l) if w + l else None, "Units": round(w * 100 / 110 - l, 2)})
    return pd.DataFrame(rows)


def record_text(hist: pd.DataFrame, tier: str = "High") -> str:
    r = tier_record(hist)
    f = lambda x: f"{x['W']}-{x['L']}" + (f" ({x['Success Rate']:.1%})" if x["W"] + x["L"] else "")
    since, season = (f(x) for _, x in r[r["Confidence"] == tier].iterrows())
    return f"{tier} picks: {since} since the rules were set {config.RULES_SET_ON}, {season} all season"


def void_before(path: Path, start: str) -> int:
    """Move picks dated before `start` (YYYY-MM-DD) out of the active history
    into data/pick_history_voided.csv. They no longer count anywhere (History,
    Success Rate, Portfolio), but nothing is deleted."""
    if not start:
        return 0
    hist = load(path)
    if hist.empty:
        return 0
    old = hist[hist["date"].astype(str) < start]
    if old.empty:
        return 0
    archive = path.with_name("pick_history_voided.csv")
    prev = load(archive) if archive.exists() else pd.DataFrame(columns=COLUMNS)
    frames = [f for f in (prev, old) if not f.empty]
    pd.concat(frames, ignore_index=True).drop_duplicates(["date", "game_id", "pick_type"]).to_csv(archive, index=False)
    save(hist[hist["date"].astype(str) >= start], path)
    return len(old)
