"""Every setting for the model. Change a value, commit, and the next run uses it."""

# Season is the year it ends (2026-27 = 2027). None = work it out from the date.
SEASON = None
# Picks dated before this don't count (they move to pick_history_voided.csv).
TRACK_FROM = "2026-11-07"

# ---------------------------------------------------------------- Projection
# Projected margin = ESPN's current BPI difference minus home court.
HOME_COURT_POINTS = 3.0
TEMPO_BASELINE = 68.0      # league-average possessions per game
PRIOR_GAMES = 8            # how many games the starting ratings count for
MARGIN_STDEV = 11.0        # spread of results; turns a margin into a win %

# ---------------------------------------------------------------- Confidence tiers
# Possession edge (profiles.py): the underdog's expected edge in offensive
# rebounding + turnovers against this opponent, in standard units. The means,
# deviations and cutoffs were measured on games before 2026-12-01.
POSS_ORB_MEAN = -0.03647
POSS_ORB_SD = 0.08054
POSS_TOV_MEAN = -0.01749
POSS_TOV_SD = 0.04677
# High   = underdog, possession edge above HIGH_POSS_EDGE (top 25%), not
#          missing a regular
# Medium = underdog ESPN also likes by less than MEDIUM_EDGE_MAX points,
#          possession edge above MEDIUM_POSS_EDGE (median), not missing a regular
# Low    = everything else (not a bet)
HIGH_POSS_EDGE = 0.8957
MEDIUM_POSS_EDGE = 0.0836
MEDIUM_EDGE_MAX = 6.0
# The rules were chosen and checked on games through this date. Only later
# games are a fair test, so the site always shows them separately.
RULES_SET_ON = "2026-12-17"
# A "regular" averages this many minutes in the games they play.
REGULAR_MINUTES = 20.0

# ---------------------------------------------------------------- Odds and markets
# The Odds API: put the key in the ODDS_API_KEY secret (or data/odds_api_key.txt
# on your own computer). Never put it in this file; the repo is public.
ODDS_API_REGIONS = "us"
# Each market costs 1 request per run. The free plan has 500 a month; "spreads,
# h2h" at 7 runs a day uses about 430.
ODDS_API_MARKETS = "spreads,h2h"
ODDS_API_BOOKMAKERS = ""   # optional, e.g. "draftkings,fanduel,betmgm"
# "consensus" = most common line across books; "espn" = DraftKings first.
LINE_SOURCE = "consensus"
# Prediction markets (win % only): the regular-season game listings.
KALSHI_SERIES = ["KXNCAAMBGAME"]
POLYMARKET_SERIES_ID = "10470"

# ---------------------------------------------------------------- Portfolio
PORTFOLIO_STAKE = 100
PORTFOLIO_PRICE = -110

# ---------------------------------------------------------------- Downloads
ESPN_SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
ESPN_GROUP = "50"          # all Division I games
PLAYER_BOX_SCORES_PER_RUN = 400
NEXT_SLATE_DAYS = 10       # on a day with no games, how far ahead to look
HTTP_TIMEOUT = 30
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/129.0 Safari/537.36")
