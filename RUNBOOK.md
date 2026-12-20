# Runbook

What each alert means, who acts on it and how to close it. Team and job names come from `config/feeds.toml`. The ECB ones (`fx-data-oncall`, `eod_pnl`, `fx_risk_report`) are examples, since nothing downstream reads the feed yet.

## Before you act on any alert

Run the check with a fresh poll:

```bash
python -m feeds.router --log arrivals.csv --poll
```

The hourly poller often runs hours late, so a `missing` from the log alone is usually a file that is already out. If the alert goes away after the poll, there's nothing to do.

## Alerts

| Alert | Means | Who acts | What to do |
|---|---|---|---|
| `missing` | Past `late_after` and the file still isn't there | Owner (paged at `high` or `critical`) | Check the source page by hand. If it's really not out, check the vendor's status page or notices, tell the consumers listed in the alert that their run will be late, and decide whether they wait or run on yesterday's data. |
| `late` | The file came out after `late_after` | Owner, by level | Nothing to fetch, it's already there. Make sure the consumers reran after it arrived. If the same feed is late often, raise it with the vendor or move `late_after`. |
| `unknown` | No publish time in the header, and the poller first saw it after the cutoff | Nobody right away (daily digest) | Look at the source to see when it really came out. If a feed keeps doing this, find another way to get its publish time. |
| Reconciliation `BREACH` | ECB EUR/USD and the second source differ by more than the limit (100 bps) | FX data owner | Compare both rates with a third source. Check for a stale date, an inverted rate (USD/EUR instead of EUR/USD) or a typo in the source. Hold anything that used the bad rate until it's fixed. |

## Where alerts go

| Level | Goes to |
|---|---|
| `critical`, `high` | Page to the feed's `owner` |
| `medium` | Alerts channel, tagging the owner |
| `low` | Daily digest |

A feed with no `owner` goes to `data-alerts`.

## Resolving

The router sends each feed and day once, plus again if its level goes up. A late file that finally arrives doesn't send an "all clear", so post in the thread yourself when consumers have what they need.

Don't delete a feed-day from `alert_state.json` after it's handled, or the next run sends it again.

## Planned closures

Weekends and holidays come from the feed's `calendar` (`TARGET`, `US` or `SG`). The checks don't know about half days or one-off closures. On those days, expect an alert and close it by hand.
