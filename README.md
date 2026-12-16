# Late-Data-Alerts

A small Python tool that notices when reference and market data feeds arrive late. So far it logs real release times for one feed and has a config that says when each feed is due. It doesn't detect late data or send alerts yet.

## Data

The one feed so far is the [ECB daily euro FX reference rates](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml), which need no API key. A GitHub Actions workflow polls it and writes a row to `data/arrivals.csv` on the `data-log` branch the first time it sees a new data date.

| Column | Meaning |
|---|---|
| `source` | Feed name, same as `name` in the config |
| `data_date` | The day the rates are for |
| `last_modified_utc` | When the ECB published the file, from its HTTP header |
| `first_seen_utc` | When the poller noticed it |

The workflow is set to run hourly, but GitHub skips most of those runs. For the first six data dates (8 to 15 Dec 2026), the ECB published 3 to 4 minutes before 16:00 Frankfurt time each day, while the poller saw the file between 41 minutes and almost 22 hours later. Lateness has to be judged on `last_modified_utc`, because `first_seen_utc` would make every one of those days look late.

## Feed config

Each feed gets one entry in `config/feeds.toml`:

```toml
[[feed]]
name = "ecb_fx"
calendar = "TARGET"
timezone = "Europe/Berlin"
expected_by = 16:00:00
late_after = 16:30:00
```

`calendar` says whose holidays apply: `TARGET`, `US` or `SG`. Both times are in the feed's own timezone, so they stay right when the clocks change. Data that lands between `expected_by` and `late_after` is slow but still fine.

The loader stops with an error that names the feed if a field is missing, misspelled or doesn't make sense.

## How to run

You need Python 3.12 or newer. The tool itself only uses the standard library.

```bash
python -m feeds.schedule --day 2026-12-16   # each feed's window in local time and UTC
python -m feeds.poller --log arrivals.csv   # poll the ECB once
```

The first command only works out the times. It doesn't check holidays yet.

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
- Why this severity rule?
- What would you change if this watched 200 feeds instead of a handful?
-->
