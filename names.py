"""Match a team name from ESPN, a sportsbook or a prediction market to the
ratings. Names are normalized first (State -> St, no punctuation), so spelling
differences don't matter. Teams that don't match are not Division I."""
from __future__ import annotations

import re


def key(name: str) -> str:
    s = name.lower().strip()
    s = s.replace("’", "'").replace("é", "e").replace("ñ", "n").replace("@", " ")
    s = re.sub(r"\buniversity\b", " ", s)
    s = re.sub(r"\bstate\b", "st", s)
    s = re.sub(r"\bsaint\b", "st", s)
    s = re.sub(r"[.'()]", "", s)
    s = re.sub(r"[-/]", " ", s)
    s = s.replace("&", " and ")
    return re.sub(r"\s+", " ", s).strip()


class TeamMatcher:
    def __init__(self, teams: list[str]):
        self.exact = set(teams)
        self.by_key = {}
        for n in teams:
            self.by_key.setdefault(key(n), n)
        self.unmatched: set[str] = set()

    def match(self, *candidates: str) -> str | None:
        cands = [c for c in candidates if c]
        for c in cands:
            if c in self.exact:
                return c
        for c in cands:
            if key(c) in self.by_key:
                return self.by_key[key(c)]
        if cands:
            self.unmatched.add(cands[0])
        return None
