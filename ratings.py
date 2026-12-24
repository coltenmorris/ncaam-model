"""Team ratings, from ESPN only.

ESPN's current BPI (downloaded every run) drives the projected margin.

Power Rankings are this model's own ratings: the season starts from the first
ESPN BPI saved (data/preseason_SEASON.csv), then every finished game in the
box-score log (data/player_log.json) nudges both teams toward what happened:

  expected points per 100 possessions (home) = home offense + away defense
                                  - average + half the home-court edge
  error = actual - expected   (capped so one blowout can't swing a rating)
  each team's offense and defense move by error / (games played + PRIOR_GAMES)

The games are replayed from the start on every run, so each one counts exactly
once and nothing extra has to be downloaded or stored. If ESPN
can't be reached, the last BPI saved (data/bpi_SEASON.csv) is used.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import requests

import config
from names import TeamMatcher

BPI_URL = ("https://site.web.api.espn.com/apis/fitt/v3/sports/basketball/"
           "mens-college-basketball/powerindex")
LEAGUE_AVG_EFF = 105.0    # average points per 100 possessions
BPI_TO_100 = 100 / 70     # BPI is per 70 possessions
ERROR_CAP = 30.0          # biggest error one game can count for
PRIOR_COLS = ["team", "conf", "bpi", "bpi_off", "bpi_def", "as_of"]


def season_for(day: date) -> int:
    """Season label = the year it ends (Nov 2026 -> 2027)."""
    if config.SEASON:
        return int(config.SEASON)
    return day.year + 1 if day.month >= 8 else day.year


def _team_name(t: dict) -> str:
    """School name from an ESPN team object ('Duke Blue Devils' -> 'Duke')."""
    if t.get("location"):
        return t["location"]
    full, mascot = t.get("displayName") or "", t.get("name") or ""
    if mascot and full.endswith(" " + mascot):
        return full[: -len(mascot) - 1]
    return t.get("shortDisplayName") or t.get("nickname") or full


def fetch_bpi(season: int) -> pd.DataFrame:
    """ESPN's current BPI for every Division I team."""
    def get(page):
        r = requests.get(BPI_URL, params={"season": season, "seasontype": 2, "limit": 50, "page": page},
                         headers={"User-Agent": config.USER_AGENT}, timeout=config.HTTP_TIMEOUT)
        r.raise_for_status()
        return r.json()

    js = get(1)
    got = (js.get("requestedSeason") or {}).get("year") or (js.get("currentSeason") or {}).get("year") \
        or (js.get("currentValues") or {}).get("season")
    if got and int(got) != season:
        raise RuntimeError(f"ESPN returned {got} instead of {season}")
    return parse_bpi([js] + [get(p) for p in range(2, min(int((js.get("pagination") or {}).get("pages") or 1), 20) + 1)])


def parse_bpi(pages: list[dict]) -> pd.DataFrame:
    i_bpi, i_off, i_def, rows = 0, 3, 4, []
    for js in pages:
        for cat in js.get("categories") or []:
            if cat.get("name") == "bpi" and cat.get("names"):
                for i, n in enumerate(str(x).lower() for x in cat["names"]):
                    if n == "bpi":
                        i_bpi = i
                    elif "off" in n and "rank" not in n:
                        i_off = i
                    elif "def" in n and "rank" not in n:
                        i_def = i
        for t in js.get("teams") or []:
            info = t.get("team") or {}
            vals = next((c.get("values") or [] for c in t.get("categories") or [] if c.get("name") == "bpi"), [])
            try:
                off, dfn = float(vals[i_off]), float(vals[i_def])
            except (IndexError, TypeError, ValueError):
                continue
            rows.append({"team": _team_name(info),
                         "conf": ((info.get("group") or {}).get("abbreviation") or "").upper(),
                         "bpi": float(vals[i_bpi]) if vals[i_bpi] is not None else off + dfn,
                         "bpi_off": off, "bpi_def": dfn})
    if len(rows) < 200:
        raise RuntimeError(f"only {len(rows)} teams returned")
    return pd.DataFrame(rows)


def starting_point(data_dir: Path, season: int, now: pd.DataFrame | None, today: date) -> pd.DataFrame:
    """The first BPI saved this season. Created on the season's first run."""
    path = Path(data_dir) / f"preseason_{season}.csv"
    if path.exists():
        return pd.read_csv(path)
    if now is None:
        raise RuntimeError("ESPN BPI is unavailable and no starting ratings are saved for this season yet")
    df = now.assign(as_of=today.isoformat())[PRIOR_COLS]
    df.to_csv(path, index=False)
    return df


def learn(start: pd.DataFrame, log: dict, before: str = "9999") -> tuple[pd.DataFrame, int]:
    """Replay every finished game dated before `before`. Returns (ratings, games used)."""
    base = float(config.TEMPO_BASELINE)
    T = {r.team: {"o": LEAGUE_AVG_EFF + r.bpi_off * BPI_TO_100, "d": LEAGUE_AVG_EFF - r.bpi_def * BPI_TO_100,
                  "n": 0, "poss": 0.0, "w": 0, "l": 0} for r in start.itertuples()}
    avg = sum(t["o"] + t["d"] for t in T.values()) / (2 * len(T))
    as_of = str(start["as_of"].iloc[0])
    prior, hca = float(config.PRIOR_GAMES), float(config.HOME_COURT_POINTS)
    matcher, ids, used = TeamMatcher(list(T)), {}, 0

    def tempo(t):
        return (base * prior + t["poss"]) / (prior + t["n"])

    games = [(g["date"], gid, g) for gid, g in (log or {}).get("games", {}).items()
             if not g.get("nobox") and g["date"] < before]
    for day, _, g in sorted(games, key=lambda x: x[:2]):
        sides = []
        for tid in (g.get("home"), g.get("away")):
            x = g["teams"].get(tid) or {}
            if tid not in ids:
                ids[tid] = matcher.match(x.get("name"))
            sides.append((T.get(ids[tid]), x.get("score"), (x.get("stats") or {}).get("poss")))
        (H, sh, ph), (A, sa, pa) = sides
        if H is None or A is None or sh is None or sa is None:
            continue                       # not two Division I teams
        for t, won in ((H, sh > sa), (A, sa > sh)):
            t["w" if won else "l"] += 1
        if day < as_of:
            continue                       # already part of the starting ratings
        p = (ph + pa) / 2 if ph and pa else (tempo(H) + tempo(A)) / 2
        edge = 0.0 if g.get("neutral") else hca * 100 / p / 2
        cap = lambda e: max(-ERROR_CAP, min(ERROR_CAP, e))
        eh = cap(sh * 100 / p - (H["o"] + A["d"] - avg + edge))
        ea = cap(sa * 100 / p - (A["o"] + H["d"] - avg - edge))
        kh, ka = 1 / (H["n"] + 1 + prior), 1 / (A["n"] + 1 + prior)
        H["o"] += kh * eh
        A["d"] += ka * eh
        A["o"] += ka * ea
        H["d"] += kh * ea
        for t in (H, A):
            t["n"] += 1
            t["poss"] += p
        used += 1

    df = pd.DataFrame([{"team": r.team, "conf": r.conf, "record": f"{T[r.team]['w']}-{T[r.team]['l']}",
                        "adj_o": T[r.team]["o"], "adj_d": T[r.team]["d"], "adj_t": tempo(T[r.team])}
                       for r in start.itertuples()])
    df["net_rtg"] = df["adj_o"] - df["adj_d"]
    for col, src, asc in (("rank", "net_rtg", False), ("adj_o_rank", "adj_o", False),
                          ("adj_d_rank", "adj_d", True), ("adj_t_rank", "adj_t", False)):
        df[col] = df[src].rank(ascending=asc, method="min").astype(int)
    return df.sort_values("rank").reset_index(drop=True), used


def load(data_dir: Path, log: dict, today: date, season: int) -> tuple[pd.DataFrame, str, str | None]:
    """(ratings with ESPN's current BPI attached, source text, problem or None)."""
    now, problem = None, None
    try:
        now = fetch_bpi(season)
    except Exception as e:
        problem = f"ESPN BPI unavailable ({e.__class__.__name__}: {str(e)[:120]}); using the last saved copy"
        saved = Path(data_dir) / f"bpi_{season}.csv"
        now = pd.read_csv(saved) if saved.exists() else None
    else:
        now.to_csv(Path(data_dir) / f"bpi_{season}.csv", index=False)
    df, used = learn(starting_point(data_dir, season, now, today), log)
    if now is not None:
        cur = now.set_index("team")
        for c in ("bpi", "bpi_off", "bpi_def"):
            df[c] = df["team"].map(cur[c])
        df["bpi_rank"] = df["bpi"].rank(ascending=False, method="min")
        df["conf"] = df["team"].map(cur["conf"]).fillna(df["conf"])   # early-season listings lack it
    else:
        for c in ("bpi", "bpi_off", "bpi_def", "bpi_rank"):
            df[c] = None
    return df, f"ESPN BPI, plus {used} finished games", problem
