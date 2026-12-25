"""Import temporary synthetic CSVs, train markets and verify their API forecasts."""

import argparse
import csv
import json
import os
import random
import subprocess
from datetime import datetime, timedelta, timezone
from math import cos, pi, sin
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

START = datetime(2025, 9, 1, tzinfo=timezone.utc)
DAYS = 112


def generate(path, code, region, random_seed):
    rng = random.Random(random_seed)
    step = timedelta(minutes=region["interval_minutes"])
    slots = timedelta(days=1) // step
    zone = ZoneInfo(region["timezone"])
    start = START + timedelta(minutes=region["utc_grid_offset_minutes"])
    capacity = 20_000 if code == "gb" else 11_000
    with path.open("w", newline="", encoding="utf-8") as output:
        columns = ["datetime", "load_mw", "price", *region["factors"]]
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        for slot in range((DAYS + 1) * slots):
            timestamp = start + slot * step
            local = timestamp.astimezone(zone)
            hour = local.hour + local.minute / 60
            day = slot / slots
            heating = 8 + 7 * sin(day / 6) + 4 * cos(day / 2)
            day_curve = cos(2 * pi * (hour - 17) / 24)
            temperature = round(18 - heating + 4 * day_curve + rng.gauss(0, 0.5), 3)
            wind = round(6 + 3 * sin(day / 3.6) + rng.random() * 2, 3)
            solar = round(max(0, 620 * cos(2 * pi * (hour - 12) / 24)), 3)
            gas = round(28 + 6 * cos(day / 9) + 3 * sin(day / 2.7), 3)
            renewable = round(wind * capacity / 28 + solar * capacity / 2400, 3)
            outage = 700 if 9 <= (slot // slots) % 28 <= 11 else 0
            imports = 800 * sin(day / 3)
            holiday = int((slot // slots) % 30 == 18)
            workday = int(local.weekday() < 5 and not holiday)
            load = (
                capacity + 0.17 * capacity * day_curve + 0.09 * capacity * workday
                + 0.015 * capacity * max(14 - temperature, 0) + rng.gauss(0, capacity * 0.012)
            )
            price = (
                45 + 1.35 * gas + 0.0028 * (load - capacity)
                - 0.011 * renewable + 0.023 * outage - 0.005 * imports
                + rng.gauss(0, 3.5)
            )
            values = {
                "temperature_c": temperature, "humidity_pct": 69 - heating,
                "wind_speed_mps": wind, "solar_irradiance_wm2": solar,
                "gas_price": gas, "carbon_price": 49 + 2 * cos(day / 10),
                "renewable_generation_mw": renewable, "outage_capacity_mw": outage,
                "net_import_mw": imports, "is_holiday": holiday,
                "scheduled_industrial_load_mw": capacity * 0.09 * workday,
            }
            writer.writerow({
                "datetime": local.isoformat(),
                "load_mw": round(load, 4) if slot < DAYS * slots else "",
                "price": round(price, 4) if slot < DAYS * slots else "",
                **{key: values[key] for key in region["factors"]},
            })


def call(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(
        os.environ.get("SMOKE_API_URL", "http://127.0.0.1:8000") + path,
        data=body,
        headers={"Content-Type": "application/json", "X-API-Key": os.environ["API_KEY"]},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-file", action="append", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--extra-region", action="append", default=[])
    args = parser.parse_args()
    compose = ["docker", "compose"]
    for path in args.compose_file or [Path("compose.public.yml")]:
        compose.extend(["-f", str(path)])
    if args.project:
        compose.extend(["-p", args.project])

    configured = call("/forecast/regions")
    report = {}
    with TemporaryDirectory() as directory:
        for seed, code in enumerate(("gb", "us-nyiso", *args.extra_region), start=22):
            region = configured[code]
            csv_path = Path(directory) / f"{code}.csv"
            generate(csv_path, code, region, seed)
            container_path = f"/tmp/{code}-regional-test.csv"
            subprocess.run([*compose, "cp", str(csv_path), f"api:{container_path}"], check=True)
            cli = [*compose, "exec", "-T", "api", "python", "-m", "jobs.regional"]
            subprocess.run([*cli, "import", "--region", code, container_path], check=True)
            output = subprocess.check_output([*cli, "train", "--region", code])
            metrics = json.loads(output)
            assert call(f"/forecast/models/{code}/metrics") == metrics

            expected = 1440 // region["interval_minutes"]
            start = (START + timedelta(days=DAYS, minutes=region["utc_grid_offset_minutes"])).isoformat()
            answer = call("/forecast", {"region": code, "start": start, "periods": expected})
            assert len(answer["predictions"]) == expected
            assert answer["missing_factors"] == []
            assert answer["price_unit"] == region["currency"] + "/MWh"
            assert datetime.fromisoformat(answer["predictions"][0]["datetime"]) == datetime.fromisoformat(start)
            assert all(row["load_mw"] > 0 and "price" in row for row in answer["predictions"])

            # A request without a start begins immediately after the last actual.
            first = call("/forecast", {"region": code})["predictions"][0]
            assert first == answer["predictions"][0]
            invalid_hour_count = {"region": code, "periods": expected + 1}
            try:
                call("/forecast", invalid_hour_count)
            except HTTPError as error:
                assert error.code == 422
            else:
                raise AssertionError("More than one day was accepted")

            for target, result in metrics.items():
                assert result["scored_samples"] == result["held_out_samples"] > 0
                assert result["model"]["mae"] < max(
                    result["previous_day"]["mae"], result["previous_week"]["mae"]
                ), (code, target, result)
            report[code] = metrics
            print(f"{code}: verified {expected} forecast points")

    if args.report:
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
