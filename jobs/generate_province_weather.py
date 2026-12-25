import os
import csv
from collections import defaultdict
from config.config import PROCESSED_DATA_DIR
from database.db import get_connection

# 省份 -> 所属城市 + 人口权重（常住人口，单位万人，用于加权平均）
PROVINCE_CITIES = {
    "广东省": {
        "广州": 1873,
        "深圳": 1779,
        "佛山": 955,
    },
    "海南省": {
        "海口": 293,
        "三亚": 103,
    },
}

# 需要加权平均的数值字段
NUMERIC_FIELDS = [
    "temperature", "humidity", "apparent_temp", "wind_speed",
    "wind_direction", "solar_rad", "ghi", "dni", "precipitation",
]


def fetch_city_rows(cities):
    """从数据库取这些城市的逐小时天气，返回 {datetime: {city: {field: value}}}"""
    conn = get_connection()
    c = conn.cursor(dictionary=True)
    placeholders = ",".join(["%s"] * len(cities))
    c.execute(
        f"""SELECT datetime, city, temperature, humidity, apparent_temp, wind_speed,
                   wind_direction, solar_rad, ghi, dni, precipitation
            FROM weather_data
            WHERE city IN ({placeholders})
            ORDER BY datetime""",
        tuple(cities),
    )
    rows = c.fetchall()
    conn.close()

    grouped = defaultdict(dict)
    for r in rows:
        grouped[r["datetime"]][r["city"]] = r
    return grouped


def weighted_average(grouped, weights):
    """对每个时间点做人口加权平均，返回按时间排序的省级记录列表"""
    result = []
    for dt in sorted(grouped.keys()):
        city_rows = grouped[dt]
        agg = {"datetime": dt}
        for field in NUMERIC_FIELDS:
            total_w = 0.0
            total_v = 0.0
            for city, weight in weights.items():
                row = city_rows.get(city)
                if row is None or row[field] is None:
                    continue
                total_v += float(row[field]) * weight
                total_w += weight
            agg[field] = round(total_v / total_w, 2) if total_w > 0 else None
        result.append(agg)
    return result


def export_csv(province, records):
    """导出为 CSV 到 data/processed/"""
    os.makedirs(PROCESSED_DATA_DIR, exist_ok=True)
    path = os.path.join(PROCESSED_DATA_DIR, f"{province}_天气_逐小时.csv")
    fieldnames = ["datetime"] + NUMERIC_FIELDS
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            writer.writerow(rec)
    print(f"{province} 已导出 {len(records)} 条到 {path}")
    return path


def save_to_db(province, records):
    """写回 weather_data 表，city 填省名。先删旧的省级数据避免重复"""
    conn = get_connection()
    c = conn.cursor()
    c.execute("DELETE FROM weather_data WHERE city = %s", (province,))
    batch = [
        (
            rec["datetime"], province, rec["temperature"], rec["humidity"],
            rec["apparent_temp"], rec["wind_speed"], rec["wind_direction"],
            rec["solar_rad"], rec["ghi"], rec["dni"], rec["precipitation"],
        )
        for rec in records
    ]
    c.executemany(
        """INSERT INTO weather_data
           (datetime, city, temperature, humidity, apparent_temp, wind_speed,
            wind_direction, solar_rad, ghi, dni, precipitation)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        batch,
    )
    conn.commit()
    conn.close()
    print(f"{province} 已写回数据库，共 {len(records)} 条")


def main():
    for province, weights in PROVINCE_CITIES.items():
        cities = list(weights.keys())
        grouped = fetch_city_rows(cities)
        if not grouped:
            print(f"{province} 没有找到城市数据，跳过")
            continue
        records = weighted_average(grouped, weights)
        export_csv(province, records)
        save_to_db(province, records)
        print()


if __name__ == "__main__":
    main()
