"""
Stove energy and stove temperature box plots, before vs after the stove.

What it does
  For every house, it works out two kinds of "area under the curve" for each
  day and draws two boxes per house (one for the pre days, one for the post days):
    1. Hobo power (watts) -> energy used that day, in watt-hours.
    2. Geocene stove temperature (left and right burner) -> degrees x hours.

  
  between two neighboring readings we multiply the average value by the time
  between them, then add that up over the whole day. That is the area under the
  curve.
  Example (power): 1,200 W for 30 minutes counts as 1,200 x 0.5 = 600 watt-hours.
  Example (temperature): 40 C for 30 minutes counts as 40 x 0.5 = 20 C x hours.

  - Each dot is one day for one house.
  - Each box covers the middle half of that house's days, and the black line
    inside is the median day.
  - The Hobo plug monitor only records after the induction stove is installed,
    so the energy plot has post boxes only.

Things to know
  - The temperature area includes the room-temperature baseline. A burner that
    sits at 25 C all day already adds about 600 C x hours, so the cooking
    spikes are a small part of the total. --temp-baseline 30 counts only the
    degrees above 30 C instead, which shows the cooking more clearly.
  - A day with less data recorded gets a smaller number, because there is less
    time to add up. The first and last day of each phase are usually partial.
    The hours_covered column shows how much of each day was recorded, and
    --min-hours leaves out days below a cutoff.


Outputs, in --output-dir:
  stove_daily_integral.csv     one row per house / measure / phase / day
  stove_house_summary.csv      median across days, one row per house / measure / phase
  hobo_energy_boxplot.png
  geocene_left_temperature_boxplot.png
  geocene_right_temperature_boxplot.png

Usage:
    python make_hobo_geocene_boxplots.py output --output-dir stove_plots
    python make_hobo_geocene_boxplots.py output --output-dir stove_plots --temp-baseline 30
    python make_hobo_geocene_boxplots.py output --output-dir stove_plots --min-hours 20
    python make_hobo_geocene_boxplots.py output\\H5.csv output\\H8.csv
"""

import argparse
import glob
import os
import re
from datetime import timedelta

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

PDT_OFFSET = timedelta(hours=7)
PHASE_COLORS = {"pre": "#9ecae1", "post": "#3182bd"}

# name, instrument, variable, y-axis label, title, file name
MEASURES = [
    ("hobo_energy", "Hobo", "power", "Daily energy (watt-hours)",
     "Hobo stove energy -- daily, by house, pre vs post", "hobo_energy_boxplot.png"),
    ("geocene_left", "Geocene", "stove_temp_left", "Daily stove temperature, area under the curve (\u00b0C\u00b7hours)",
     "Geocene left burner temperature -- daily integrated, by house, pre vs post", "geocene_left_temperature_boxplot.png"),
    ("geocene_right", "Geocene", "stove_temp_right", "Daily stove temperature, area under the curve (\u00b0C\u00b7hours)",
     "Geocene right burner temperature -- daily integrated, by house, pre vs post", "geocene_right_temperature_boxplot.png"),
]


def house_sort_key(house_id):
    return int(re.sub(r"\D", "", house_id))


def find_house_files(inputs):
    paths = []
    for item in inputs:
        if os.path.isdir(item):
            paths.extend(glob.glob(os.path.join(item, "H*.csv")))
        else:
            paths.append(item)
    return sorted(
        (path for path in paths if re.match(r"^H\d+\.csv$", os.path.basename(path), re.IGNORECASE)),
        key=lambda path: house_sort_key(os.path.basename(path)),
    )


def load_stove_readings(path):
    readings = pd.read_csv(path, usecols=["house_id", "phase", "timestamp_utc", "instrument", "variable", "value"],
                           parse_dates=["timestamp_utc"])
    readings = readings[readings["instrument"].isin(["Hobo", "Geocene"])].copy()
    readings["value"] = pd.to_numeric(readings["value"], errors="coerce")
    return readings.dropna(subset=["value"])


def daily_integral(readings, instrument, variable, max_gap_minutes, min_hours, baseline):
    series = readings[(readings["instrument"] == instrument) & (readings["variable"] == variable)]
    series = series.sort_values("timestamp_utc").reset_index(drop=True)
    if len(series) < 2:
        return pd.DataFrame()

    values = series["value"]
    if baseline:
        values = (values - baseline).clip(lower=0)  # only the part above the baseline counts

    next_time = series["timestamp_utc"].shift(-1)
    next_values = values.shift(-1)
    next_phase = series["phase"].shift(-1)
    gap_minutes = (next_time - series["timestamp_utc"]).dt.total_seconds() / 60
    usable = (gap_minutes > 0) & (gap_minutes <= max_gap_minutes) & (next_phase == series["phase"])

    hours = gap_minutes[usable] / 60
    area = (values + next_values)[usable] / 2 * hours
    pieces = pd.DataFrame({
        "house_id": series.loc[usable, "house_id"],
        "phase": series.loc[usable, "phase"],
        "day": (series.loc[usable, "timestamp_utc"] - PDT_OFFSET).dt.date,
        "area": area,
        "hours": hours,
    })
    daily = pieces.groupby(["house_id", "phase", "day"]).agg(value=("area", "sum"), hours_covered=("hours", "sum")).reset_index()
    return daily[daily["hours_covered"] >= min_hours]


def make_boxplot(daily_values, y_label, title, y_max, output_path):
    houses = sorted(daily_values["house_id"].unique(), key=house_sort_key)
    figure, axes = plt.subplots(figsize=(max(7, 1.1 * len(houses) + 2), 5))
    random_generator = np.random.default_rng(0)

    for position, house_id in enumerate(houses):
        for offset, phase in ((-0.2, "pre"), (0.2, "post")):
            values = daily_values[(daily_values["house_id"] == house_id) & (daily_values["phase"] == phase)]["value"]
            if values.empty:
                continue
            box_position = position + offset
            axes.boxplot(
                values, positions=[box_position], widths=0.35, patch_artist=True, showfliers=False,
                boxprops=dict(facecolor=PHASE_COLORS[phase]), medianprops=dict(color="black", linewidth=1.5),
            )
            jitter = random_generator.uniform(-0.06, 0.06, len(values))
            axes.scatter(box_position + jitter, values, s=12, color="black", alpha=0.5, zorder=3)
            days_above = int((values > y_max).sum()) if y_max else 0
            if days_above:
                axes.text(box_position, y_max, f"\u25b2{days_above}", ha="center", va="top", fontsize=9, color="dimgray")

    axes.set_xticks(range(len(houses)))
    axes.set_xticklabels(houses)
    axes.set_xlim(-0.6, len(houses) - 0.4)
    axes.set_ylabel(y_label)
    axes.set_title(title)
    axes.grid(axis="y", alpha=0.3)
    if y_max:
        axes.set_ylim(-0.05 * y_max, y_max)
        axes.annotate(f"Days above {y_max:g} are not shown; \u25b2n marks how many.", xy=(0, -0.12),
                      xycoords="axes fraction", fontsize=8, color="dimgray")
    axes.legend(handles=[Patch(facecolor=PHASE_COLORS["pre"], label="pre"), Patch(facecolor=PHASE_COLORS["post"], label="post")],
                loc="upper left", bbox_to_anchor=(1.01, 1))
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(figure)
    print(f"Saved {output_path}")


def build_arg_parser():
    parser = argparse.ArgumentParser(description="Hobo energy and Geocene stove temperature (area under the curve), pre vs post, per house")
    parser.add_argument("inputs", nargs="+", help="A folder holding the H<N>.csv files, or the H<N>.csv files themselves")
    parser.add_argument("--output-dir", default="stove_plots", help="Folder to save the tables and figures into")
    parser.add_argument("--max-gap-minutes", type=float, default=10.0, help="Leave out the time between two readings that are further apart than this (default 10)")
    parser.add_argument("--min-hours", type=float, default=0.0, help="Leave out days with fewer than this many hours of data (default 0 keeps every day)")
    parser.add_argument("--temp-baseline", type=float, default=0.0, help="For the temperature plots, count only the degrees above this temperature in C (default 0 = the whole area under the curve)")
    parser.add_argument("--energy-y-max", type=float, default=0.0, help="Top of the y-axis on the energy plot (default 0 = show everything)")
    parser.add_argument("--temp-y-max", type=float, default=0.0, help="Top of the y-axis on the temperature plots (default 0 = show everything)")
    return parser


def main():
    args = build_arg_parser().parse_args()
    os.makedirs(args.output_dir, exist_ok=True)

    paths = find_house_files(args.inputs)
    if not paths:
        print("No H<N>.csv files found")
        return

    tables = []
    for path in paths:
        house_id = os.path.splitext(os.path.basename(path))[0].upper()
        readings = load_stove_readings(path)
        found = []
        for name, instrument, variable, _, _, _ in MEASURES:
            baseline = args.temp_baseline if instrument == "Geocene" else 0
            daily = daily_integral(readings, instrument, variable, args.max_gap_minutes, args.min_hours, baseline)
            if daily.empty:
                continue
            daily.insert(1, "measure", name)
            tables.append(daily)
            found.append(f"{name} {daily['day'].nunique()} days")
        print(f"{house_id}: {', '.join(found) if found else 'no Hobo or Geocene data -- skipped'}")
    if not tables:
        print("Nothing to plot")
        return
    daily_values = pd.concat(tables, ignore_index=True)

    daily_path = os.path.join(args.output_dir, "stove_daily_integral.csv")
    daily_values.to_csv(daily_path, index=False)
    print(f"Saved {daily_path}")

    summary = daily_values.groupby(["house_id", "measure", "phase"]).agg(
        median_value=("value", "median"), days=("day", "nunique")).reset_index()
    summary["house_number"] = summary["house_id"].map(house_sort_key)
    summary = summary.sort_values(["measure", "house_number", "phase"], ascending=[True, True, False]).drop(columns="house_number")
    summary_path = os.path.join(args.output_dir, "stove_house_summary.csv")
    summary.to_csv(summary_path, index=False)
    print(f"Saved {summary_path}")

    for name, instrument, _, y_label, title, file_name in MEASURES:
        subset = daily_values[daily_values["measure"] == name]
        if subset.empty:
            print(f"No data for {name} -- skipped {file_name}")
            continue
        y_max = args.energy_y_max if instrument == "Hobo" else args.temp_y_max
        label, plot_title = y_label, title
        if instrument == "Geocene" and args.temp_baseline:
            label = f"Daily stove temperature above {args.temp_baseline:g} \u00b0C (\u00b0C\u00b7hours)"
            plot_title = title.replace("daily integrated", f"daily integrated above {args.temp_baseline:g} \u00b0C")
        make_boxplot(subset, label, plot_title, y_max or None, os.path.join(args.output_dir, file_name))


if __name__ == "__main__":
    main()