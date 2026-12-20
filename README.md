# Late-Data-Alerts

A small Python tool that notices when reference and market data feeds arrive late. It logs real release times for one feed, checks each day against that feed's due time (skipping weekends and holidays), ranks the late and missing days by how bad they are, and decides who hears about each one. It prints the messages and doesn't post them anywhere yet. A Streamlit board shows the status grid, the alert queue and what would be sent, and an eval script compares it with a plain "is the file there yet?" cron.

![Feed status board](docs/img/board.png)

```mermaid
flowchart LR
    ECB[ECB daily FX XML] --> P[poller.py]
    P --> L[(data/arrivals.csv on data-log)]
    L --> D[LatenessDetector]
    C[config/feeds.toml] --> D
    D --> S[SeverityRanker]
    S --> R[AlertDeduper + AlertRouter]
    R --> M[page / channel / digest]
    SIM[simulate.py] --> E[evaluate.py]
    L --> E
    E --> RES[results/eval_*.csv]
    ECB --> REC[reconcile.py]
    ER[open.er-api.com] --> REC
```

## Data

The one feed so far is the [ECB daily euro FX reference rates](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml), which need no API key. A GitHub Actions workflow polls it and writes a row to `data/arrivals.csv` on the `data-log` branch the first time it sees a new data date.

| Column | Meaning |
|---|---|
| `source` | Feed name, same as `name` in the config |
| `data_date` | The day the rates are for |
| `last_modified_utc` | When the ECB published the file, from its HTTP header |
| `first_seen_utc` | When the poller noticed it |

The workflow is set to run hourly, but GitHub skips most of those runs. For the first eight data dates (8 to 17 Dec 2026), the ECB published 3 to 4 minutes before 16:00 Frankfurt time each day, while the poller saw the file between 41 minutes and almost 22 hours later. Lateness has to be judged on `last_modified_utc`, because `first_seen_utc` would make every one of those days look late.

## Feed config

Each feed gets one entry in `config/feeds.toml`:

```toml
[[feed]]
name = "ecb_fx"
calendar = "TARGET"
timezone = "Europe/Berlin"
expected_by = 16:00:00
late_after = 16:30:00
consumers = ["eod_pnl", "fx_risk_report"]
impact = "high"
owner = "fx-data-oncall"
```

`calendar` says whose holidays apply: `TARGET` (ECB), `US` (New York Stock Exchange) or `SG` (Singapore public holidays). The dates come from the [holidays](https://github.com/vacanza/holidays) package. Both times are in the feed's own timezone, so they stay right when the clocks change. Data that lands between `expected_by` and `late_after` is slow but still fine.

`consumers`, `impact` and `owner` are optional. `consumers` lists who depends on the feed, and `impact` (`high`, `normal` or `low`, default `normal`) says how much it hurts them when the data is late. `owner` is the team that fixes it. The two ECB consumers and the owner above are example names, since nothing downstream reads the feed yet.

The loader stops with an error that names the feed if a field is missing, misspelled or doesn't make sense.

## Lateness check

The detector gives every day since the start of the log one status:

| Status | Meaning |
|---|---|
| `on_time` | Published by `late_after` |
| `late` | Published after `late_after` |
| `missing` | Past `late_after` and the log has no data |
| `waiting` | No data, but the cutoff hasn't passed |
| `closed` | Weekend or holiday, so nothing is due |
| `unknown` | The server sent no publish time and the poller first saw the file after the cutoff |

Minutes late are counted from `expected_by`. All eight logged dates (8 to 17 Dec) are `on_time`.

`missing` is only as good as the last poll. One minute after the cutoff, the log had no row yet on any of those eight days, so a check based on the log alone would have called all eight missing. Poll right before checking to avoid that. The ECB file only holds the latest day, so a day the poller skips completely also stays `missing`.

The check doesn't handle half days, or feeds that deliver the morning after their data date.

## Severity

Every `late`, `missing` or `unknown` day becomes an alert with one of four levels: `low`, `medium`, `high`, `critical`.

| Step | Rule |
|---|---|
| Start from minutes late | under 60 is `low`, 60 to 239 is `medium`, 240 or more is `high` |
| Still missing | one level up, because consumers have nothing to work with yet |
| `impact = "high"` | one level up |
| `impact = "low"` | one level down |
| `unknown` | always `low`, since there's no proof it was late |

Levels stop at `low` and `critical`. The queue puts the highest level first. Inside a level, missing comes before late and late before unknown, then more minutes late, then the newer day.

```
high     ecb_fx 2026-12-17 Thu missing  +31m  -> eod_pnl, fx_risk_report  (31m late, still missing, high impact)
```

That line is what the log alone gives at 15:31 UTC on 17 Dec, one minute after the cutoff. Replaying that moment for each of the eight logged days gives a `high` alert every time, and every one is false: the file was out before 16:00 but the poller hadn't seen it yet. As with the lateness check, poll right before ranking. On the full log the queue is empty.

## Routing and dedup

Each alert goes to one place, picked by its level:

| Level | Where it goes |
|---|---|
| `critical`, `high` | Pages the feed's `owner` |
| `medium` | Posted in the alerts channel, tagging the owner |
| `low` | The daily digest |

A feed with no `owner` goes to `data-alerts`.

The router remembers the level it last sent for each feed and day in `alert_state.json`. The same feed and day only sends again if its level goes up. That way a check that runs every hour sends one message for a missing file instead of one per run, and a missing day that later turns up late stays quiet unless it got worse. Messages look like this:

```
page     [HIGH] ecb_fx 2026-12-18 still missing, 31m past 16:00 Europe/Berlin | paging @fx-data-oncall | blocks eod_pnl, fx_risk_report
```

That one is false too: it's the log alone at 15:31 UTC on 18 Dec, before the poller had seen a file that came out at 15:56 Frankfurt time. `--poll` runs the poller right before the check for this reason. On the full log the router sends nothing.

## Simulated incidents

The real feed hasn't been late once, so `feeds/simulate.py` makes a fake log to test against. It covers four feeds in `config/sim_feeds.toml` (only `ecb_fx` is real) over business days from 2 Nov to 18 Dec 2026, with a fixed seed. Each feed-day gets one outcome: on time, slow but before the cutoff, late by up to 10 hours, missing, or on time or late with no publish time in the header. The poller delay is random too, between 5 minutes and 10 hours.

The true answer for each day comes from the made-up publish time and the cutoff, written to `sim/incidents.csv`. The simulator doesn't import the detector, so the detector can be graded against it. With seed 7 there are 137 feed-days: 122 fine, 11 late and 4 missing.

## Results

`feeds/evaluate.py` replays a check every hour at :17 UTC (the poller's cron minute) and counts every message two systems would send:

- the tool: detector, severity and router, with dedup state kept between runs
- a naive cron: every weekday hour after `expected_by`, if today's file isn't in the log, send a message. No slack, no dedup, no holiday calendar.

Each runs in two modes. `log_only` reads the arrival log as the poller wrote it, so it inherits the poller's delays. `poll_first` acts as if the poller ran right before each check, which is what `router --poll` does.

On the simulated set (4 feeds, 2 Nov to 18 Dec 2026, 137 feed-days, 15 of them late or missing):

| Mode | System | Messages | Feed-days alerted | Bad days caught | Precision (feed-days) | Recall |
|---|---|---|---|---|---|---|
| poll_first | tool | 26 | 17 | 15 of 15 | 88.2% | 100% |
| poll_first | naive | 158 | 24 | 15 of 15 | 62.5% | 100% |
| log_only | tool | 184 | 116 | 15 of 15 | 12.9% | 100% |
| log_only | naive | 744 | 134 | 15 of 15 | 11.2% | 100% |

With polling first, the tool sends 83.5% fewer messages than the naive cron and catches the same 15 incidents. The 2 extra feed-days it flags are files with no publish time that the poller saw after the cutoff, which come out as `unknown` at `low`. Without polling first, both systems drown in false "missing" alerts, because the log is hours behind the feed.

On the real ECB log (9 business days, 8 to 18 Dec 2026), nothing was late or missing, so every message is a false alarm. Reading the log alone, the naive cron sends 46 and the tool 7. With polling first, both send 0.

![Messages sent, naive vs tool](docs/img/eval.png)

![ECB publish times and when the poller saw them](docs/img/arrivals.png)

Limits: the incidents are simulated, because the real feed hasn't been late once. The simulator draws publish times on its own and doesn't import the detector, but I picked its outcome mix, so the numbers say more about the rules than about real vendor behaviour.

## Reconciliation

`feeds/reconcile.py` compares the ECB EUR/USD rate with the one from [open.er-api.com](https://open.er-api.com) (free, no key) and flags a gap above 100 basis points. The two sources fix at different times of day, so gaps of a few dozen bps are normal. A wrong, stale or inverted rate would be far past 1%. It exits 2 on a breach, and with `--out` it appends a row to a CSV. The showcase workflow runs it and keeps the rows in `results/reconcile.csv`.

What each alert means and who acts on it is in [RUNBOOK.md](RUNBOOK.md).

## How to run

You need Python 3.12 or newer.

```bash
pip install -r requirements.txt
git fetch origin data-log
git show origin/data-log:data/arrivals.csv > arrivals.csv
python -m feeds.poller --log arrivals.csv     # poll the ECB once
python -m feeds.detector --log arrivals.csv   # one status per day
python -m feeds.severity --log arrivals.csv   # ranked alert queue
python -m feeds.router --log arrivals.csv --poll   # poll, then print new alerts
```

Add `--as-of 2026-12-16T15:00:00Z` to see what the detector would have said at that moment. To rebuild the simulated set and route it:

```bash
python -m feeds.simulate
python -m feeds.router --log sim/arrivals.csv --config config/sim_feeds.toml --from 2026-11-02 --state sim_state.json
```

To rerun the eval and the reconciliation check:

```bash
python -m feeds.evaluate --log sim/arrivals.csv --config config/sim_feeds.toml \
  --incidents sim/incidents.csv --start 2026-11-02 --end 2026-12-18
python -m feeds.evaluate --log arrivals.csv --config config/feeds.toml --start 2026-12-08 --end 2026-12-18
python -m feeds.reconcile
```

To open the board:

```bash
pip install -r app/requirements.txt
streamlit run app/main.py
```

The board reads the real log straight from the `data-log` branch on GitHub and falls back to the simulated set if it can't. The `showcase` workflow (manual) reruns the eval and the reconciliation check, redraws the charts and takes the board screenshot.

To print each feed's window in local time and UTC:

```bash
python -m feeds.schedule --day 2026-12-16
```

Tests and lint:

```bash
pip install -r requirements-dev.txt
pytest -q
ruff check .
```

## Credits

The idea comes from the freshness monitors and alerts in [elementary-data/elementary](https://github.com/elementary-data/elementary) (Apache-2.0). This is a small Python version written from scratch.

Built with AI coding assistance. The design decisions below are mine.

## Decisions & what I'd change

<!-- Write this yourself, 150-250 words. Some prompts:
- Why judge lateness on the ECB's publish time and not on when the poller saw the file?
- Why have both expected_by and late_after instead of one deadline?
- Why store times in the feed's own timezone instead of UTC?
- Why can a day be unknown instead of late?
- Why this severity rule?
- Why dedup on feed and day, and only re-send when the level goes up?
- What would you change if this watched 200 feeds instead of a handful?
-->
