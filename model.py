"""The projection, the edge against the line, and the pick for each game.

T1 = away team, T2 = home team. Spreads are from T1's side (+5 = T1 gets 5)."""
from __future__ import annotations

import math

import pandas as pd

import config


def pick_and_tier(edge, t1_line, poss_edge=None, dog_out=None):
    """(pick side, confidence tier). Tier rules are explained in config.py.

    edge      projected T1 margin + T1 line (> 0 favors T1)
    t1_line   the T1 spread (> 0 = T1 is the underdog)
    poss_edge the underdog's possession edge (profiles.py), None if unknown
    dog_out   regulars the underdog is missing (players.py), None if unknown"""
    if t1_line is None or edge is None:
        return None, ""
    dog = "T1" if t1_line > 0 else "T2" if t1_line < 0 else None
    espn_side = None if edge == 0 else ("T1" if edge > 0 else "T2")
    healthy = not (dog_out is not None and dog_out == dog_out and dog_out > 0)
    if dog and poss_edge is not None and poss_edge == poss_edge and healthy:
        if poss_edge > config.HIGH_POSS_EDGE:
            return dog, "High"
        if espn_side == dog and abs(edge) < config.MEDIUM_EDGE_MAX and poss_edge > config.MEDIUM_POSS_EDGE:
            return dog, "Medium"
    return espn_side, "Low"


def projection(espn_t1, espn_t2, local_proj, neutral):
    """Projected T1 margin: ESPN's current BPI difference minus home court, or
    the model's own ratings when ESPN's is missing."""
    try:
        v = float(espn_t1) - float(espn_t2) - (0 if neutral else config.HOME_COURT_POINTS)
        if v == v:
            return v, "ESPN BPI"
    except (TypeError, ValueError):
        pass
    return local_proj, "Local ratings"


def _t1(home_val):
    """Flip a home-team number to the T1 (away) side."""
    return None if home_val is None else -home_val


def build_rows(games: list[dict], matcher) -> list[dict]:
    """Turn ESPN games (plus attached odds) into model input rows."""
    from odds_api import standard_line
    rows = []
    for g in games:
        a, h = g["away"], g["home"]
        cons_home = g.get("cons_home_line")
        std, _ = standard_line(g)
        cons = (cons_home, f"Consensus ({g.get('n_books', 0)} books)" if cons_home is not None else "", "CONS")
        if g.get("pregame_home_line") is not None:
            # game has started: keep the line the pick was made on
            line, source, tag = g["pregame_home_line"], g.get("pregame_source") or "Pregame line (logged)", "PRE"
        elif config.LINE_SOURCE == "consensus" and cons_home is not None:
            line, source, tag = cons
        elif std:
            line, tag = std["home_pt"], std["tag"]
            source = std["source"] if std["is_dk"] else f"{std['source']} (no DraftKings line)"
        else:
            line, source, tag = cons

        fav = None if not line else ("T2" if line < 0 else "T1")
        line_text = "" if line is None else "EVEN" if line == 0 else \
            f"{(h if fav == 'T2' else a)['abbr']} -{abs(line):g}"
        home_p = g.get("book_home_prob")
        mkts = [g[k] for k in ("kalshi_home_prob", "poly_home_prob") if g.get(k) is not None]
        rows.append({
            "game_id": g["game_id"], "start": g.get("start"),
            "date": g["start"].date() if g.get("start") else None,
            "time": g.get("time", ""), "tv": g.get("tv", ""),
            "espn_t1": a["location"] or a["short"], "espn_t2": h["location"] or h["short"],
            "t1": matcher.match(a["location"], a["short"], a["display"]),
            "t2": matcher.match(h["location"], h["short"], h["display"]),
            "t1_id": str(a.get("id") or ""), "t2_id": str(h.get("id") or ""),
            "venue": g.get("venue", ""), "neutral": g.get("neutral", False),
            "line_text": line_text, "line_source": source, "line_tag": tag if line is not None else "",
            "over_under": g.get("over_under"), "spread": None if line is None else abs(line), "fav": fav,
            "t1_line": _t1(line) if line else line,
            "best_t1": g.get("best_away_line"), "best_t2": g.get("best_home_line"), "n_books": g.get("n_books"),
            "kalshi_t1_prob": None if g.get("kalshi_home_prob") is None else 1 - g["kalshi_home_prob"],
            "poly_t1_prob": None if g.get("poly_home_prob") is None else 1 - g["poly_home_prob"],
            "mkt_t1_prob": (1 - sum(mkts) / len(mkts)) if mkts else (None if home_p is None else 1 - home_p),
            "books": g.get("books", {}),
        })
    return rows


def run_model(rows: list[dict], ratings: pd.DataFrame) -> pd.DataFrame:
    """One result row per game. Columns starting with _ are for internal use."""
    r = ratings.set_index("team")
    out = []
    for row in rows:
        t1, t2, t1_line = row["t1"], row["t2"], row["t1_line"]
        rec = {
            "game_id": row["game_id"], "_start": row.get("start"),
            "Date": row["date"], "Time": row["time"], "TV": row["tv"],
            "T1 Team": t1 or f"{row['espn_t1']} (not Division I)",
            "T2 Team": t2 or f"{row['espn_t2']} (not Division I)",
            "Venue": row["venue"], "Neutral": "Yes" if row["neutral"] else "",
            "Line": row["line_text"], "O/U": row["over_under"],
        }
        if t1 not in r.index or t2 not in r.index:
            out.append(rec)
            continue
        a, b = r.loc[t1], r.loc[t2]
        pace = (a["adj_t"] + b["adj_t"]) / 2
        local = (a["net_rtg"] - b["net_rtg"]) * pace / 100 - (0 if row["neutral"] else config.HOME_COURT_POINTS)
        proj, proj_src = projection(a.get("bpi"), b.get("bpi"), local, row["neutral"])
        edge = None if t1_line is None else proj + t1_line
        dog = None if not t1_line else ("T1" if t1_line > 0 else "T2")
        dog_out = row.get("t1_out") if dog == "T1" else row.get("t2_out") if dog == "T2" else None
        side, tier = pick_and_tier(edge, t1_line, row.get("poss_edge"), dog_out)
        pick_edge = None if not side else (edge if side == "T1" else -edge)
        pick_line = None if not side else (t1_line if side == "T1" else -t1_line)
        rec.update({
            "Line Source": row["line_source"], "Line Tag": row["line_tag"], "T1 Line": t1_line,
            "Best T1": row["best_t1"], "Best T2": row["best_t2"], "Books": row["n_books"],
            "Edge Pick": "" if not side else
                         f"{t1 if side == 'T1' else t2} {'PK' if pick_line == 0 else format(pick_line, '+g')}",
            "Confidence": tier, "Poss Edge": row.get("poss_edge"), "Edge Size": pick_edge,
            "Dog Regulars Out": dog_out,
            "Proj T1 Margin": proj, "Proj Source": proj_src, "Local Proj T1 Margin": local,
            "ESPN BPI Proj T1 Margin": proj if proj_src == "ESPN BPI" else None,
            "Model T1 Win%": 0.5 * (1 + math.erf(proj / (config.MARGIN_STDEV * math.sqrt(2)))),
            "Market T1 Win%": row.get("mkt_t1_prob"),
            "Kalshi T1 Win%": row.get("kalshi_t1_prob"), "Poly T1 Win%": row.get("poly_t1_prob"),
            "Avg Tempo": pace,
            "_t1_line": t1_line, "_edge_side": side, "_edge": pick_edge,
        })
        for s, x in (("T1", a), ("T2", b)):
            rec.update({f"{s} Rk": int(x["rank"]), f"{s} Off": x["adj_o"], f"{s} Def": x["adj_d"],
                        f"{s} Net": x["net_rtg"], f"{s} AdjT": x["adj_t"], f"{s} BPI": x.get("bpi"),
                        f"{s} BPI Off": x.get("bpi_off"), f"{s} BPI Def": x.get("bpi_def")})
        out.append(rec)
    return pd.DataFrame(out)
