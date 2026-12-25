import requests
import time
from datetime import datetime, timedelta
from config.config import CITY_LIST
from database.repository import WeatherRepository

repo = WeatherRepository()

HISTORY_URL = "https://archive-api.open-meteo.com/v1/archive"

def fetch_city_history(name, lat, lon, start_date, end_date):
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": "temperature_2m,relative_humidity_2m,apparent_temperature,"
                  "wind_speed_10m,wind_direction_10m,shortwave_radiation,"
                  "direct_normal_irradiance,precipitation",
        "timezone": "Asia/Shanghai"
    }
    res = requests.get(HISTORY_URL, params=params, timeout=30)
    data = res.json()

    if "hourly" not in data:
        print(f"{name} 获取失败：{data}")
        return []

    hourly = data["hourly"]
    times = hourly["time"]
    records = []

    for i, t in enumerate(times):
        records.append((
            t.replace("T", " ") + ":00",
            name,
            hourly["temperature_2m"][i],
            hourly["relative_humidity_2m"][i],
            hourly["apparent_temperature"][i],
            hourly["wind_speed_10m"][i],
            hourly["wind_direction_10m"][i],
            hourly["shortwave_radiation"][i],
            hourly["direct_normal_irradiance"][i],
            hourly["precipitation"][i]
        ))
    return records

def main():
    end = datetime.now()
    start = end - timedelta(days=365*5)

    for city_info in CITY_LIST:
        name = city_info["name"]
        lat = city_info["lat"]
        lon = city_info["lon"]
        all_records = []
        seg_start = start
        while seg_start < end:
            seg_end = min(seg_start + timedelta(days=365), end)
            s_str = seg_start.strftime("%Y-%m-%d")
            e_str = seg_end.strftime("%Y-%m-%d")
            records = fetch_city_history(name, lat, lon, s_str, e_str)
            all_records.extend(records)
            print(f"{name} {s_str}~{e_str} 抓取 {len(records)} 条")
            seg_start = seg_end + timedelta(days=1)
            time.sleep(1)

        # 一次性批量写入数据库
        if all_records:
            repo.insert_batch(all_records)
            print(f"{name} 批量写入完成，共 {len(all_records)} 条\n")

if __name__ == "__main__":
    main()