"""
Ogawa NO2 box plots by location: pre vs post, one dot per house.

  Reads the Ogawa automation spreadsheet (one row per house and visit) and makes
  box plots with one pair of boxes (pre, post) for each place in the home:
    Average across all locations, Kitchen near stove, Kitchen far from stove,
    Dining / living, Hallway / bedroom.
  Each dot is one house. The line in each box is the median house.

  contains "near stove"                          -> Kitchen near stove
  contains "far"                                 -> Kitchen far from stove
  contains "living" or "dining"                  -> Dining / living
  anything else (hall, upstairs, bedroom, closet) -> Hallway / bedroom
  If a house has two badges in one group (H8 has two in the living room), the
  house's value for that group is their average, so every house is one dot.
  "Average across all locations" is the average of the house's four room badges.
  Outdoor badges are not a location here; they are only used in the math below.

The math
  indoor - outdoor = the spreadsheet's "use_this" column (room badge - outdoor badge)
  I/O ratio        = room badge / outdoor badge


Outputs, in --output-dir:
  ogawa_location_values.csv                  one row per house / phase / location
  ogawa_location_indoor_minus_outdoor.png
  ogawa_location_io_ratio.png

Usage:
    python make_ogawa_location_boxplots.py ogawa_autumation.xlsx --output-dir ogawa_location_plots
    python make_ogawa_location_boxplots.py ogawa_autumation.xlsx --exclude-houses H3 H5
"""

import argparse
import os
import re

import matplotlib.pyplot as plt
import numpy as np
import openpyxl
import pandas as pd
from matplotlib.patches import Patch

PHASE_COLORS = {"pre": "#9ecae1", "post": "#3182bd"}
PHASE_BY_VISIT = {1: "pre", 2: "post"}
LOCATIONS = ["Average across all locations", "Kitchen near stove", "Kitchen far from stove",
             "Dining / living", "Hallway / bedroom"]
ROOM_NUMBERS = [1, 2, 3, 4]


def house_sort_key(house_id):
    return int(re.sub(r"\D", "", house_id))


def location_group(placement):
    text = str(placement).lower()
    if "near" in text:
        return "Kitchen near stove"
    if "far" in text:
        return "Kitchen far from stove"
    if "living" in text or "dining" in text:
        return "Dining / living"
    return "Hallway / bedroom"


def load_rooms(path):
    worksheet = openpyxl.load_workbook(path, data_only=True).active
    header = [cell.value for cell in worksheet[1]]
    rows = []
    notes = []
    for values in worksheet.iter_rows(min_row=2, values_only=True):
        record = dict(zip(header, values))
        phase = PHASE_BY_VISIT.get(record.get("Visit Number"))
        outdoor = record.get("Ogawa_5_Outdoor_use_this")
        if phase is None or not record.get("House") or outdoor in (None, ""):
            continue
        house_id = str(record["House"]).strip()
        if record.get("Notes"):
            notes.append(f"{house_id} {phase.upper()} -- {record['Notes']}")
        for number in ROOM_NUMBERS:
            raw = record.get(f"Ogawa_{number}_raw")
            if raw in (None, ""):
                continue
            rows.append({
                "house_id": house_id, "phase": phase, "badge": number,
                "placement": str(record.get(f"Ogawa_{number}_Placement")).strip(),
                "location": location_group(record.get(f"Ogawa_{number}_Placement")),
                "indoor_minus_outdoor": record.get(f"Ogawa_{number}_use_this"),
                "io_ratio": raw / outdoor if outdoor else np.nan,
            })
    return pd.DataFrame(rows), notes


def one_value_per_house(rooms):
    by_group = rooms.groupby(["house_id", "phase", "location"], as_index=False)[["indoor_minus_outdoor", "io_ratio"]].mean()
    overall = rooms.groupby(["house_id", "phase"], as_index=False)[["indoor_minus_outdoor", "io_ratio"]].mean()
    overall["location"] = LOCATIONS[0]
    table = pd.concat([overall, by_group], ignore_index=True)
    table["house_number"] = table["house_id"].map(house_sort_key)
    return table.sort_values(["house_number", "location", "phase"]).drop(columns="house_number")


def make_boxplot(table, column, title, y_label, reference_line, output_path):
    figure, axes = plt.subplots(figsize=(11, 5.5))
    random_generator = np.random.default_rng(0)

    for position, location in enumerate(LOCATIONS):
        for offset, phase in ((-0.2, "pre"), (0.2, "post")):
            values = table[(table["location"] == location) & (table["phase"] == phase)][column].dropna()
            if values.empty:
                continue
            box_position = position + offset
            axes.boxplot(
                values, positions=[box_position], widths=0.35, patch_artist=True, showfliers=False,
                boxprops=dict(facecolor=PHASE_COLORS[phase]), medianprops=dict(color="black", linewidth=1.5),
            )
            jitter = random_generator.uniform(-0.06, 0.06, len(values))
            axes.scatter(box_position + jitter, values, s=16, color="black", alpha=0.6, zorder=3)

    axes.axhline(reference_line, color="gray", linestyle="--", linewidth=1, zorder=0)
    axes.set_xticks(range(len(LOCATIONS)))
    axes.set_xticklabels([location.replace(" locations", "\nlocations").replace(" stove", "\nstove") for location in LOCATIONS])
    axes.set_xlim(-0.6, len(LOCATIONS) - 0.4)
    axes.set_ylabel(y_label)
    axes.set_title(title)
    axes.grid(axis="y", alpha=0.3)
    axes.legend(handles=[Patch(facecolor=PHASE_COLORS["pre"], label="pre"), Patch(facecolor=PHASE_COLORS["post"], label="post")],
                loc="upper left", bbox_to_anchor=(1.01, 1))
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(figure)
    print(f"Saved {output_path}")


def build_arg_parser():
    parser = argparse.ArgumentParser(description="Ogawa NO2 box plots by location, pre vs post, one dot per house")
    parser.add_argument("values_file", help="The Ogawa automation .xlsx file")
    parser.add_argument("--output-dir", default="ogawa_location_plots", help="Folder to save the table and figures into")
    parser.add_argument("--exclude-houses", nargs="*", default=[], help="Houses to leave out, for example H3 H5")
    return parser


def main():
    args = build_arg_parser().parse_args()
    os.makedirs(args.output_dir, exist_ok=True)

    rooms, notes = load_rooms(args.values_file)
    excluded = {house.upper() for house in args.exclude_houses}
    rooms = rooms[~rooms["house_id"].str.upper().isin(excluded)]
    for note in notes:
        print(f"Note: {note}")
    if excluded:
        print(f"Left out: {', '.join(sorted(excluded))}")

    table = one_value_per_house(rooms)
    table_path = os.path.join(args.output_dir, "ogawa_location_values.csv")
    table.to_csv(table_path, index=False)
    print(f"Saved {table_path}")
    print(f"{rooms['house_id'].nunique()} houses: {', '.join(sorted(rooms['house_id'].unique(), key=house_sort_key))}")

    make_boxplot(table, "indoor_minus_outdoor", "Ogawa NO2 indoor minus outdoor, by location, pre vs post",
                 "Indoor minus outdoor NO2 (ppb)", 0.0, os.path.join(args.output_dir, "ogawa_location_indoor_minus_outdoor.png"))
    make_boxplot(table, "io_ratio", "Ogawa NO2 indoor / outdoor ratio, by location, pre vs post",
                 "Indoor / outdoor NO2 (ratio)", 1.0, os.path.join(args.output_dir, "ogawa_location_io_ratio.png"))


if __name__ == "__main__":
    main()