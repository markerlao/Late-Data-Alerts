# Feed status board: grid of on-time / late / missing days, the alert queue and what would be sent.
import os
import sys
import tempfile
import urllib.request
from datetime import UTC, datetime, timedelta

# streamlit runs this file from app/, so the repo root has to be added for the feeds package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import streamlit as st

from feeds.detector import read_arrivals, run_checks
from feeds.evaluate import with_poll_first
from feeds.router import AlertDeduper, AlertRouter, format_message, process
from feeds.schedule import load_schedules
from feeds.severity import SeverityRanker

REAL_URL = "https://raw.githubusercontent.com/markerlao/Late-Data-Alerts/data-log/data/arrivals.csv"
SIM = ("sim/arrivals.csv", "config/sim_feeds.toml")
REAL_CONFIG = "config/feeds.toml"
WINDOW_DAYS = 10
MAX_MESSAGES = 5

COLORS = {
    "on_time": "#c8e6c9",
    "late": "#ffcc80",
    "missing": "#ef9a9a",
    "unknown": "#cfd8dc",
    "waiting": "#cfd8dc",
    "closed": "#f2f2f2",
}


@st.cache_data(ttl=3600)
def download_log(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read().decode("utf-8")


def load_real_log():
    text = download_log(REAL_URL)
    # read_arrivals wants a path, so park the download in a temp file
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as handle:
        handle.write(text)
    try:
        return read_arrivals(handle.name)
    finally:
        os.remove(handle.name)


def load_data(source):
    if source == "Real ECB feed":
        try:
            return load_real_log(), load_schedules(REAL_CONFIG), True
        except Exception as error:  # noqa: BLE001 (any download problem falls back to the sim)
            st.warning(f"Could not load the real log ({error}), showing the simulated set.")
    log_path, config_path = SIM
    return read_arrivals(log_path), load_schedules(config_path), False


def status_grid(checks):
    days = sorted({check.day for check in checks})
    feeds = sorted({check.feed for check in checks})
    grid = pd.DataFrame("", index=feeds, columns=[day.isoformat() for day in days])
    for check in checks:
        grid.loc[check.feed, check.day.isoformat()] = check.status
    return grid


def color_cell(status):
    return f"background-color: {COLORS.get(status, '#ffffff')}"


def queue_table(alerts):
    rows = []
    for alert in alerts:
        check = alert.check
        rows.append(
            {
                "level": alert.level,
                "feed": check.feed,
                "day": check.day.isoformat(),
                "status": check.status,
                "minutes late": check.minutes_late,
                "consumers": ", ".join(alert.consumers),
                "reasons": ", ".join(alert.reasons),
            }
        )
    return pd.DataFrame(rows)


def show_eval():
    st.subheader("Eval")
    found = False
    for name in ["sim", "real"]:
        path = f"results/eval_{name}.csv"
        if os.path.exists(path):
            found = True
            st.caption(f"{name} set, from {path}")
            st.dataframe(pd.read_csv(path), hide_index=True)
    if not found:
        st.info("No eval results yet, run python -m feeds.evaluate")
        return
    if os.path.exists("results/eval_sim.csv"):
        sim = pd.read_csv("results/eval_sim.csv")
        chart = sim.pivot(index="mode", columns="system", values="messages")
        st.caption("Messages sent on the simulated set, naive vs tool")
        st.bar_chart(chart, stack=False)


def main():
    st.set_page_config(page_title="Feed status board", layout="wide")
    st.title("Feed status board")

    source = st.sidebar.radio("Data source", ["Real ECB feed", "Simulated set"])
    arrivals, schedules, is_real = load_data(source)

    if is_real:
        default_moment = datetime.now(UTC)
    else:
        default_moment = datetime(2026, 12, 18, 20, tzinfo=UTC)
    day = st.sidebar.date_input("As of (UTC date)", value=default_moment.date())
    hour = st.sidebar.slider("As of hour (UTC)", 0, 23, default_moment.hour)
    poll_first = st.sidebar.checkbox("Poll right before checking", value=True)

    as_of = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
    if poll_first:
        arrivals = with_poll_first(arrivals)

    start = as_of.date() - timedelta(days=WINDOW_DAYS - 1)
    checks = run_checks(arrivals, schedules, start, as_of)

    st.subheader("Feed status")
    counts = {"on_time": 0, "late": 0, "missing": 0}
    for check in checks:
        if check.status in counts:
            counts[check.status] += 1
    left, middle, right = st.columns(3)
    left.metric("On time", counts["on_time"])
    middle.metric("Late", counts["late"])
    right.metric("Missing", counts["missing"])
    st.dataframe(status_grid(checks).style.map(color_cell))

    st.subheader("Alert queue")
    alerts = SeverityRanker(schedules).rank(checks)
    if alerts:
        st.dataframe(queue_table(alerts), hide_index=True)
    else:
        st.success("Nothing late or missing in this window")

    st.subheader("Alert preview")
    notices = process(alerts, AlertDeduper(), AlertRouter(schedules))
    if not notices:
        st.success("No new alerts")
    else:
        with st.container(border=True):
            st.markdown("**#data-alerts**")
            for notice in notices[:MAX_MESSAGES]:
                text = format_message(notice, schedules[notice.alert.check.feed])
                if notice.destination == "page":
                    text = "**PAGE** " + text
                st.markdown(text)
        if len(notices) > MAX_MESSAGES:
            st.caption(f"{len(notices) - MAX_MESSAGES} more not shown")

    show_eval()


main()
