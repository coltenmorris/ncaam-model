"""Team possession profiles from the box-score log (data/player_log.json).

For each team, using only games BEFORE the date asked for:
  offensive rebounding rate   ORB% = OREB / (OREB + opponent DREB)
  turnover rate               TO%  = turnovers / possessions
for its offense and for its defense (what opponents did against it), each
adjusted once for schedule (minus how far its opponents sat from average).

Possession edge (from the underdog's side) =
    (dog's expected ORB% - favorite's expected ORB%, in standard units)
  + (favorite's expected TO% - dog's expected TO%, in standard units)
where a team's expected rate in a game = its offense + the other team's defense.
A high possession edge means the underdog should win the rebounding and
turnover battle: extra shots that the betting line under-prices.

Constants (config.POSS_*) were measured on games before 2026-12-01; the
High / Medium cutoffs were the 75th / 50th percentiles there.
"""
from __future__ import annotations

VERSION = "2026-11-25.1"

from bisect import bisect_left

import config

MIN_GAMES = 4
ORB_MEAN = float(getattr(config, "POSS_ORB_MEAN", -0.03647))
ORB_SD = float(getattr(config, "POSS_ORB_SD", 0.08054))
TOV_MEAN = float(getattr(config, "POSS_TOV_MEAN", -0.01749))
TOV_SD = float(getattr(config, "POSS_TOV_SD", 0.04677))
_NEED = ("fgm", "fga", "tpm", "tpa", "fta", "oreb", "reb", "tov", "poss")


class Profiles:
    def __init__(self, log: dict):
        games = {}
        for g in (log or {}).get("games", {}).values():
            if g.get("nobox") or len(g.get("teams", {})) != 2:
                continue
            (a, ta), (b, tb) = g["teams"].items()
            for me, x, op, y in ((a, ta, b, tb), (b, tb, a, ta)):
                xs, ys = x.get("stats") or {}, y.get("stats") or {}
                if x.get("score") is None or not all(k in xs and k in ys for k in _NEED):
                    continue
                poss = (xs["poss"] + ys["poss"]) / 2
                opp_dreb = ys["reb"] - ys["oreb"]
                if poss <= 0 or xs["oreb"] + opp_dreb <= 0:
                    continue
                games.setdefault(me, []).append(
                    (g["date"], op, xs["oreb"] / (xs["oreb"] + opp_dreb), xs["tov"] / poss))
        # defense = what the opponent did in the same game
        own = {t: {(d, op): (orb, tov) for d, op, orb, tov in rows} for t, rows in games.items()}
        self.rows = {}
        for t, rows in games.items():
            out = []
            for d, op, orb, tov in rows:
                o = own.get(op, {}).get((d, t))
                if o is None:
                    continue
                out.append((d, op, orb, tov, o[0], o[1]))   # date, opp, o_orb, o_tov, d_orb, d_tov
            out.sort()
            self.rows[t] = out
        self.dates = {t: [r[0] for r in rows] for t, rows in self.rows.items()}
        self._raw = {}
        self._adj = {}

    def _before(self, team, as_of):
        rows = self.rows.get(team, [])
        return rows[: bisect_left(self.dates.get(team, []), as_of)]

    def raw(self, team, as_of):
        """Average (o_orb, o_tov, d_orb, d_tov) and games, before as_of."""
        k = (team, as_of)
        if k not in self._raw:
            rows = self._before(team, as_of)
            n = len(rows)
            self._raw[k] = None if not n else (
                sum(r[2] for r in rows) / n, sum(r[3] for r in rows) / n,
                sum(r[4] for r in rows) / n, sum(r[5] for r in rows) / n, n)
        return self._raw[k]

    def adjusted(self, team, as_of):
        """Schedule-adjusted (ao_orb, ao_tov, ad_orb, ad_tov), or None under MIN_GAMES."""
        k = (team, as_of)
        if k not in self._adj:
            rows = self._before(team, as_of)
            if len(rows) < MIN_GAMES:
                self._adj[k] = None
            else:
                me = self.raw(team, as_of)
                opp = [self.raw(r[1], as_of) for r in rows]
                opp = [o for o in opp if o]
                if not opp:
                    self._adj[k] = None
                else:
                    m = len(opp)
                    od_orb = sum(o[2] for o in opp) / m   # opponents' defense (league average cancels out)
                    od_tov = sum(o[3] for o in opp) / m
                    oo_orb = sum(o[0] for o in opp) / m   # opponents' offense
                    oo_tov = sum(o[1] for o in opp) / m
                    self._adj[k] = (me[0] - od_orb, me[1] - od_tov, me[2] - oo_orb, me[3] - oo_tov)
        return self._adj[k]

    def possession_edge(self, dog, fav, as_of):
        """Underdog's possession edge in standard units, or None if unknown."""
        if not dog or not fav:
            return None
        u, f = self.adjusted(str(dog), as_of), self.adjusted(str(fav), as_of)
        if not u or not f:
            return None
        orb_m = (u[0] + f[2]) - (f[0] + u[2])     # dog's expected ORB% - fav's expected ORB%
        tov_m = (f[1] + u[3]) - (u[1] + f[3])     # fav's expected TO% - dog's expected TO%
        return (orb_m - ORB_MEAN) / ORB_SD + (tov_m - TOV_MEAN) / TOV_SD
