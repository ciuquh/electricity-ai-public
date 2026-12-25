import requests
from datetime import datetime
from config.config import CITY_LIST, API_URL, API_KEY

LOCAL_API = API_URL
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# 省份 -> 所属城市 + 人口权重（常住人口万人）
PROVINCE_CITIES = {
    "广东省": {"广州": 1873, "深圳": 1779, "佛山": 955},
    "海南省": {"海口": 293, "三亚": 103},
}

NUMERIC_FIELDS = ["temperature", "humidity", "apparent_temp", "wind_speed",
                  "wind_direction", "solar_rad", "dni", "precipitation"]

# weather API payload 用的字段名 (API用ghi, Open-Meteo返回shortwave_radiation)
API_FIELD_MAP = {
    "temperature": "temperature",
    "humidity": "humidity",
    "apparent_temp": "apparent_temp",
    "wind_speed": "wind_speed",
    "wind_direction": "wind_direction",
    "solar_rad": "ghi",       # API schema 用 ghi
    "dni": "dni",
    "precipitation": "precipitation",
}


def update():
    # 存储每个城市最新获取的数据, 用于后续省级聚合
    city_data = {}

    # ============ 1. 获取5个城市天气 ============
    for city_info in CITY_LIST:
        name = city_info["name"]
        lat = city_info["lat"]
        lon = city_info["lon"]

        params = {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "wind_speed_10m,wind_direction_10m,precipitation",
            "hourly": "shortwave_radiation,direct_normal_irradiance",
            "timezone": "Asia/Shanghai"
        }
        try:
            res = requests.get(FORECAST_URL, params=params, timeout=10)
            data = res.json()
            current = data["current"]
            now = datetime.now().strftime("%Y-%m-%d %H:%M:00")

            hourly_times = data["hourly"]["time"]
            current_hour_str = datetime.now().strftime("%Y-%m-%dT%H:00")
            idx = hourly_times.index(current_hour_str) if current_hour_str in hourly_times else 0
            ghi = data["hourly"]["shortwave_radiation"][idx]
            dni = data["hourly"]["direct_normal_irradiance"][idx]

            payload = {
                "datetime": now,
                "city": name,
                "temperature": current["temperature_2m"],
                "humidity": current["relative_humidity_2m"],
                "apparent_temp": current["apparent_temperature"],
                "wind_speed": current["wind_speed_10m"],
                "wind_direction": current["wind_direction_10m"],
                "ghi": ghi,
                "dni": dni,
                "precipitation": current["precipitation"]
            }

            res = requests.post(f"{LOCAL_API}/weather/add", json=payload, headers=HEADERS, timeout=10)
            print(f"{name} 更新成功：{current['temperature_2m']}°C")

            # 缓存城市数据用于省级聚合
            city_data[name] = payload

        except Exception as e:
            print(f"{name} 出错：{e}")

    # ============ 2. 人口加权平均生成省级天气 ============
    print()
    for province, weights in PROVINCE_CITIES.items():
        now = datetime.now().strftime("%Y-%m-%d %H:%M:00")
        province_payload = {"datetime": now, "city": province}

        for field in NUMERIC_FIELDS:
            api_field = API_FIELD_MAP[field]
            total_w = 0.0
            total_v = 0.0
            for city, weight in weights.items():
                row = city_data.get(city)
                if row is None:
                    continue
                val = row.get(api_field)
                if val is not None:
                    total_v += float(val) * weight
                    total_w += weight
            province_payload[api_field] = round(total_v / total_w, 2) if total_w > 0 else None

        try:
            res = requests.post(f"{LOCAL_API}/weather/add", json=province_payload, headers=HEADERS, timeout=10)
            print(f"{province} 更新成功：{province_payload['temperature']}°C (加权平均)")
        except Exception as e:
            print(f"{province} 出错：{e}")


if __name__ == "__main__":
    update()
