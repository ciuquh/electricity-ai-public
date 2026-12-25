"""Import regional CSV observations and train the configured targets."""

import argparse
import csv
import json
from datetime import datetime
from math import isfinite
from pathlib import Path

from config.regions import TARGETS, Region, regions
from database.regional import import_rows
from ml.regional import train_region, utc_slot


def number(value: str | None, column: str):
    if value is None or not value.strip():
        return None
    parsed = float(value)
    if not isfinite(parsed) or (column == "load_mw" and parsed < 0):
        raise ValueError(f"{column} requires a finite value" + (" >= 0" if column == "load_mw" else ""))
    return parsed


def csv_rows(path: Path, region: Region):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = reader.fieldnames or []
        allowed = {"datetime", *TARGETS, *region.factors}
        if "datetime" not in columns or len(columns) != len(set(columns)) or set(columns) - allowed:
            raise ValueError("CSV requires datetime and only configured, unique column names")
        seen = set()
        for row in reader:
            try:
                if None in row or None in row.values():
                    raise ValueError("row length does not match the header")
                timestamp = utc_slot(datetime.fromisoformat(row["datetime"]), region)
                if timestamp in seen:
                    raise ValueError("duplicate timestamp after UTC conversion")
                seen.add(timestamp)
                load, price = (number(row.get(target), target) for target in TARGETS)
                factors = {}
                for name in region.factors:
                    value = number(row.get(name), name)
                    if value is not None:
                        factors[name] = value
                if load is None and price is None and not factors:
                    raise ValueError("provide a target or at least one factor")
            except ValueError as error:
                raise ValueError(f"{path}:{reader.line_num}: {error}") from error
            yield timestamp, load, price, factors
        if not seen:
            raise ValueError("CSV contains no observations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import", help="import a UTF-8 CSV file")
    importer.add_argument("--region", required=True)
    importer.add_argument("csv_file", type=Path)
    trainer = commands.add_parser("train", help="fit and evaluate on chronological splits")
    trainer.add_argument("--region", required=True)
    trainer.add_argument("--target", choices=TARGETS, action="append",
                         help="repeat to select targets (default: both)")
    args = parser.parse_args()

    try:
        region = regions()[args.region]
        if args.command == "import":
            count = import_rows(args.region, csv_rows(args.csv_file, region))
            print(f"Imported {count} rows for {args.region}")
        else:
            metrics = train_region(args.region, region, args.target or TARGETS)
            print(json.dumps(metrics, indent=2, allow_nan=False))
    except (KeyError, OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
