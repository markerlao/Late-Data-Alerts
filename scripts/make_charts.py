import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

RESULTS = Path("results")
OUT = Path("docs/img")
CUTOFF_MINUTES = 30


def read(path):
    path = Path(path)
    if not path.exists():
        print(f"skipping, {path} is missing")
        return None
    return pd.read_csv(path)


def eval_chart():
    sim = read(RESULTS / "eval_sim.csv")
    if sim is None:
        return
    modes = list(sim["mode"].unique())
    width = 0.38
    fig, ax = plt.subplots(figsize=(7, 4))
    for offset, system, color in [(-width / 2, "naive", "#9aa5b1"), (width / 2, "tool", "#3b6ea5")]:
        rows = sim[sim["system"] == system].set_index("mode").loc[modes]
        positions = [i + offset for i in range(len(modes))]
        bars = ax.bar(positions, rows["messages"], width, label=system, color=color)
        ax.bar_label(bars)
    ax.set_xticks(range(len(modes)), modes)
    ax.set_ylabel("messages sent")
    ax.set_title("Messages sent, naive vs tool (simulated set)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT / "eval.png", dpi=150)
    plt.close(fig)


def arrivals_chart(path):
    log = read(path)
    if log is None:
        return
    log = log[log["last_modified_utc"].notna()].copy()
    log["data_date"] = pd.to_datetime(log["data_date"])
    published = pd.to_datetime(log["last_modified_utc"], utc=True)
    seen = pd.to_datetime(log["first_seen_utc"], utc=True)

    # 16:00 Berlin on the data date, DST handled by the timezone
    expected = log["data_date"].dt.tz_localize("Europe/Berlin") + pd.Timedelta(hours=16)
    minutes = (published - expected).dt.total_seconds() / 60
    hours_to_seen = (seen - published).dt.total_seconds() / 3600
    labels = log["data_date"].dt.strftime("%m-%d")

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 6), sharex=True)
    top.bar(labels, minutes, color="#3b6ea5")
    top.axhline(CUTOFF_MINUTES, color="#c0392b", linestyle="--", label="cutoff (+30 min)")
    top.set_ylabel("minutes after 16:00 Berlin")
    top.set_title("When ECB published each day's rates")
    top.legend()
    bottom.plot(labels, hours_to_seen, "o", color="#d9622b")
    bottom.set_ylabel("hours until the poller saw it")
    bottom.set_xlabel("data date")
    bottom.set_title("When the poller first saw it")
    plt.setp(bottom.get_xticklabels(), rotation=45)
    fig.tight_layout()
    fig.savefig(OUT / "arrivals.png", dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arrivals", default="arrivals.csv")
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    eval_chart()
    arrivals_chart(args.arrivals)


if __name__ == "__main__":
    main()
