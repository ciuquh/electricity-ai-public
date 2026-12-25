"""Populate an empty development database with synthetic 15-minute observations."""

from datetime import datetime, time, timedelta
from math import cos, pi, sin

from database.db import get_connection


def seed_demo():
    end = datetime.combine(datetime.now().date(), time.min)
    step = timedelta(minutes=15)
    start = end - timedelta(days=14)
    electricity = []
    weather = []
    energy = []

    for index in range(14 * 96):
        timestamp = start + index * step
        angle = 2 * pi * (index % 96) / 96
        demand = 1 - cos(angle)
        sunlight = max(0, -cos(angle))
        carbon = 65 + 4 * sin(index / 72)
        energy.append((timestamp, carbon, carbon + 3, 12, 3))

        for province, base_load in (("广东", 54000), ("海南", 3600)):
            load = base_load * (1 + 0.16 * demand) + 50 * sin(index / 23)
            price = 240 + 50 * demand + 8 * sin(index / 47)
            electricity.append((
                timestamp, province, load, price, price - 12,
                sunlight * base_load * 0.05, base_load * 0.06,
                -base_load * 0.02, load * 0.98, base_load * 0.03, 2,
            ))
            weather.append((
                timestamp, f"{province}省", 22 + 6 * demand,
                70 - 6 * demand, 23 + 6 * demand, 10 + 2 * sin(angle),
                120, 700 * sunlight, 850 * sunlight, 0,
            ))

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT IGNORE INTO electricity_data
                   (datetime, province, load_mw, price, day_ahead_price, solar_power,
                    wind_power, tie_line_mw, declared_load, maintenance_capacity_mw, maintenance_count)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                electricity,
            )
            cursor.executemany(
                """INSERT IGNORE INTO weather_data
                   (datetime, city, temperature, humidity, apparent_temp,
                    wind_speed, wind_direction, solar_rad, dni, precipitation)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                weather,
            )
            cursor.executemany(
                """INSERT IGNORE INTO energy_prices
                   (datetime, carbon_price_cea, carbon_price_gdea, gas_price_jkm, gas_price_hh)
                   VALUES (%s,%s,%s,%s,%s)""",
                energy,
            )
        connection.commit()

    print(f"Synthetic data ready: {start:%Y-%m-%d} to {end - step:%Y-%m-%d}.")


if __name__ == "__main__":
    seed_demo()
