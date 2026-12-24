"""Prediction-market win probabilities from Kalshi and Polymarket.

Both are public, no-key APIs. They give an implied win % for each team, shown
next to the model's win %; they don't affect the picks. The listings to read
are set in config.py (KALSHI_SERIES, POLYMARKET_SERIES_ID).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta

import requests

import config
from names import key

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
POLY = "https://gamma-api.polymarket.com"
def _get(url, params=None):
    for wait in (2, 5, None):
        r = requests.get(url, params=params, headers={"User-Agent": config.USER_AGENT}, timeout=config.HTTP_TIMEOUT)
        if wait is None or r.status_code not in (429, 500, 502, 503):
            break
        time.sleep(wait)          # busy: wait and try again
    r.raise_for_status()
    return r.json()


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _when(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except Exception:
        return None


# --------------------------------------------------------------------------- Kalshi
def _kalshi_price(m: dict):
    bid, ask = _f(m.get("yes_bid_dollars")), _f(m.get("yes_ask_dollars"))
    if bid is None and m.get("yes_bid") is not None:  # older cent fields
        bid, ask = _f(m.get("yes_bid")) / 100, (_f(m.get("yes_ask")) or 0) / 100
    if bid and ask and 0 < bid <= ask < 1:
        return (bid + ask) / 2
    last = _f(m.get("last_price_dollars"))
    if last is None and m.get("last_price") is not None:
        last = _f(m.get("last_price")) / 100
    return last if last and 0 < last < 1 else None


def kalshi() -> tuple[list[dict], str]:
    series = config.KALSHI_SERIES
    out = []
    for tk in series:
        cursor = None
        for _ in range(10):
            params = {"series_ticker": tk, "status": "open", "with_nested_markets": "true", "limit": 200}
            if cursor:
                params["cursor"] = cursor
            data = _get(f"{KALSHI}/events", params)
            for ev in data.get("events", []):
                if ev.get("series_ticker") and ev["series_ticker"] != tk:
                    continue
                probs, when = {}, None
                for m in ev.get("markets", []):
                    team, p = m.get("yes_sub_title") or "", _kalshi_price(m)
                    if team and p is not None:
                        probs[team] = p
                    when = when or _when(m.get("expected_expiration_time") or m.get("close_time"))
                if len(probs) >= 1:
                    out.append({"source": "kalshi", "probs": probs, "when": when, "title": ev.get("title", "")})
            cursor = data.get("cursor")
            if not cursor:
                break
    return out, f"Kalshi: {len(out)} open game markets ({', '.join(series)})"


# ----------------------------------------------------------------------- Polymarket
def polymarket() -> tuple[list[dict], str]:
    sid = str(config.POLYMARKET_SERIES_ID)
    out, offset = [], 0
    while offset < 2000:                 # Polymarket sends at most 100 a page
        evs = _get(f"{POLY}/events", {"series_id": sid, "closed": "false", "active": "true",
                                      "limit": 100, "offset": offset})
        if not evs:
            break
        offset += len(evs)
        for ev in evs:
            if str((ev.get("series") or [{}])[0].get("id", sid)) not in (sid, "None"):
                continue
            for m in ev.get("markets", []):
                smt = (m.get("sportsMarketType") or "moneyline").lower()
                if smt != "moneyline":
                    continue
                try:
                    names = json.loads(m.get("outcomes") or "[]")
                    prices = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
                except Exception:
                    continue
                if len(names) != 2 or len(prices) != 2 or {n.lower() for n in names} == {"yes", "no"}:
                    continue
                when = _when(m.get("gameStartTime") or ev.get("startTime") or ev.get("endDate"))
                out.append({"source": "poly", "probs": dict(zip(names, prices)), "when": when,
                            "title": ev.get("title", "")})
                break
    return out, f"Polymarket: {len(out)} open game markets (series {sid})"


# --------------------------------------------------------------------------- attach
def _keys(t: dict, team_name: str | None) -> set[str]:
    ks = {key(t["display"]), key(t["location"]), key(t["short"]), t["abbr"].lower()}
    if team_name:
        ks.add(key(team_name))
    return {k for k in ks if k}


def attach(games: list[dict], rows_by_id: dict, entries: list[dict]) -> None:
    for g in games:
        row = rows_by_id.get(g["game_id"], {})
        hk, ak = _keys(g["home"], row.get("t2")), _keys(g["away"], row.get("t1"))
        for e in entries:
            if e["when"] and g.get("start") and abs(e["when"] - g["start"]) > timedelta(hours=96):
                continue
            ph = pa = None
            for name, p in e["probs"].items():
                k = key(name)
                if k in hk:
                    ph = p
                elif k in ak:
                    pa = p
            if ph is None and pa is None:
                continue
            if ph is not None and pa is not None and ph + pa > 0:
                prob = ph / (ph + pa)
            elif ph is not None and len(e["probs"]) == 1:
                prob = ph
            elif pa is not None and len(e["probs"]) == 1:
                prob = 1 - pa
            else:
                continue
            g[f"{e['source']}_home_prob"] = prob
            break


def fetch_all() -> tuple[list[dict], list[str]]:
    entries, msgs = [], []
    for name, fn in (("Kalshi", kalshi), ("Polymarket", polymarket)):
        try:
            e, msg = fn()
            entries += e
            msgs.append(msg)
        except Exception as ex:
            code = getattr(getattr(ex, "response", None), "status_code", "")
            msgs.append(f"{name}: unavailable ({ex.__class__.__name__}{f' {code}' if code else ''})")
    return entries, msgs
