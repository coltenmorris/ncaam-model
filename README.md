# NCAAM Model

Picks for men's college basketball against the spread. GitHub runs it seven
times a day and publishes the site; nothing needs to run on your own computer.

## How a pick is made

1. **Projection.** ESPN's current BPI difference between the teams, with 3
   points for home court.
2. **Possession edge.** How much the underdog should gain from offensive
   rebounds and turnovers against this opponent, from both teams' box scores
   this season, adjusted for schedule.
3. **Confidence.**
   - **High** (the bet): an underdog with a top-25% possession edge that isn't
     missing a regular.
   - **Medium** (close to break-even): an underdog ESPN also likes by under 6
     points, with an above-average possession edge and no regular missing.
   - **Low** (not a bet): everything else.

The rules were chosen and checked on games through December 17, 2026. Only the
games after that are a fair test, so the site shows them separately. At -110, a
52.4% win rate breaks even.

## The site

| Tab | What it shows |
| --- | --- |
| Today | High and Medium picks. Click a game to compare sportsbooks. On a day with no games it shows the next slate. |
| Live | Live scores and how each pick is doing. |
| Results | Record since the rules were set and all season, bankroll chart, closing line value. |
| History | Every pick, with filters. |
| Rankings | This model's own team ratings compared with ESPN's. |

The Excel version and the pick history are linked at the bottom of the page.

## Running it

- **Now, or for another date:** Actions > Daily NCAAM update > Run workflow.
  Leave the date as `today`, or type `tomorrow` or a date like `2027-01-15`.
- **Settings** are in `config.py`. Commit a change and the next run uses it.
- **Odds key:** the `ODDS_API_KEY` secret (Settings > Secrets and variables >
  Actions). Each run with games uses 2 of the free plan's 500 monthly requests.
- **If a run fails,** GitHub emails you. Open the red run in Actions and read
  "Run the model". The bottom of the site lists the status of every source.
- **On your own computer:** `pip install -r requirements.txt`, then
  `python main.py`, and open `docs/index.html`.
- **Test a rule change:** edit `config.py`, then `python backtest.py`.

## Files

| File | Purpose |
| --- | --- |
| `main.py` | Runs everything in order |
| `config.py` | All settings |
| `ratings.py` | ESPN BPI and the model's own ratings |
| `profiles.py` | Possession edge |
| `players.py` | Box scores, minutes, injuries, missing regulars |
| `model.py` | Projection, pick and confidence |
| `espn.py`, `odds_api.py`, `markets.py` | Schedule and scores, sportsbooks, Kalshi and Polymarket |
| `tracker.py`, `gamelog.py` | Pick history and the research dataset |
| `backtest.py` | Re-scores the season with the current rules |
| `web.py`, `report.py` | The site and the Excel file |

| Data | Contents |
| --- | --- |
| `data/pick_history.csv` | Every pick and its result |
| `data/pick_history_retired.csv` | Old Model and Market picks, no longer made |
| `data/pick_history_voided.csv`, `pick_history_old_model_edge.csv` | Picks from before tracking began, and from the first version of the rules |
| `data/model_dataset.csv` | One row per game, for testing |
| `data/player_log.json` | Box scores for every finished game |
| `data/preseason_2027.csv`, `bpi_2027.csv` | Starting ratings, and ESPN's latest |
| `data/odds/` | The last odds saved before each game |
