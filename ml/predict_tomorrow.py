import os
import joblib
import pandas as pd
import numpy as np
import requests
from datetime import datetime, timedelta
from config.config import DB_CONFIG
from config.features import MODELS, FEATURE_MAP
from database.repository import PredictionDataRepository, PredictionRepository
import mysql.connector

data_repo = PredictionDataRepository()
pred_repo = PredictionRepository()

# 城市坐标
CITY_COORDS = {
    "广东": {"lat": 23.129, "lon": 113.264},
    "海南": {"lat": 19.200, "lon": 109.700},
}

# 新能源装机容量
CAPACITY = {
    "广东": {"wind_mw": 2000, "solar_mw": 3500},
    "海南": {"wind_mw": 2370, "solar_mw": 9870},
}

# 2026年节假日
HOLIDAYS_2026 = [
    ("2026-01-01", "2026-01-03", "元旦"),
    ("2026-02-15", "2026-02-23", "春节"),
    ("2026-04-04", "2026-04-06", "清明"),
    ("2026-05-01", "2026-05-05", "劳动节"),
    ("2026-06-19", "2026-06-21", "端午"),
    ("2026-09-25", "2026-09-27", "中秋"),
    ("2026-10-01", "2026-10-07", "国庆"),
]
WORKDAYS_ADJUSTED_2026 = [
    "2026-01-04", "2026-02-14", "2026-02-28",
    "2026-05-09", "2026-09-20", "2026-10-10",
]


def get_holiday_info(dt):
    date_str = dt.strftime("%Y-%m-%d")
    date_only = dt.date()
    for start, end, name in HOLIDAYS_2026:
        if pd.Timestamp(start).date() <= date_only <= pd.Timestamp(end).date():
            is_pre = int(date_only == pd.Timestamp(start).date())
            is_post = int(date_only == pd.Timestamp(end).date())
            return 1, is_pre, is_post, name
    if date_str in WORKDAYS_ADJUSTED_2026:
        return 2, 0, 0, "调休补班"
    return 0, 0, 0, ""


def estimate_solar_power(solar_rad, dni, capacity_mw):
    irradiance = max(float(solar_rad or 0), 0)
    if irradiance == 0 and dni:
        irradiance = float(dni) * 0.5
    return round(capacity_mw * min(irradiance / 1000.0, 1.0) * 0.80, 2)


def estimate_wind_power(wind_speed, capacity_mw):
    v = float(wind_speed or 0)
    if v < 3.0 or v > 25.0:
        return 0.0
    elif v >= 12.0:
        return round(capacity_mw * 0.95, 2)
    else:
        ratio = ((v - 3.0) ** 2) / 81.0
        return round(capacity_mw * ratio * 0.95, 2)


def fetch_weather_forecast(province, target_date):
    """从Open-Meteo获取目标日期的24小时天气预报, 失败则用数据库最近的天气"""
    coords = CITY_COORDS[province]

    # 方式1: 直接调API (不走代理)
    try:
        session = requests.Session()
        session.trust_env = False  # 不读系统代理
        params = {
            "latitude": coords["lat"],
            "longitude": coords["lon"],
            "hourly": "temperature_2m,relative_humidity_2m,apparent_temperature,"
                      "wind_speed_10m,wind_direction_10m,precipitation,"
                      "shortwave_radiation,direct_normal_irradiance",
            "timezone": "Asia/Shanghai",
            "start_date": target_date,
            "end_date": target_date,
        }
        res = session.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=30)
        data = res.json()
        hourly = data["hourly"]
        forecasts = []
        for i in range(len(hourly["time"])):
            forecasts.append({
                "temperature": hourly["temperature_2m"][i],
                "humidity": hourly["relative_humidity_2m"][i],
                "apparent_temp": hourly["apparent_temperature"][i],
                "wind_speed": hourly["wind_speed_10m"][i],
                "wind_direction": hourly["wind_direction_10m"][i],
                "solar_rad": hourly["shortwave_radiation"][i],
                "dni": hourly["direct_normal_irradiance"][i],
                "precipitation": hourly["precipitation"][i],
            })
        print(f"  天气预报来源: Open-Meteo API (实时预报)")
        return forecasts
    except Exception as e:
        print(f"  API获取失败({e}), 改用数据库最近天气")

    # 方式2: 从数据库取最近24小时的天气作为近似
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)
    city = f"{province}省"
    cur.execute("""
        SELECT * FROM weather_data
        WHERE city=%s
        ORDER BY datetime DESC LIMIT 96
    """, (city,))
    rows = cur.fetchall()
    conn.close()

    # 取最近一天的数据, 按小时取样
    forecasts = []
    if rows:
        for h in range(24):
            idx = min(h * 4, len(rows) - 1)
            row = rows[idx]
            forecasts.append({
                "temperature": float(row.get("temperature") or 0),
                "humidity": float(row.get("humidity") or 0),
                "apparent_temp": float(row.get("apparent_temp") or 0),
                "wind_speed": float(row.get("wind_speed") or 0),
                "wind_direction": float(row.get("wind_direction") or 0),
                "solar_rad": float(row.get("solar_rad") or 0),
                "dni": float(row.get("dni") or 0),
                "precipitation": float(row.get("precipitation") or 0),
            })
        print(f"  天气预报来源: 数据库最近天气 (近似)")
    return forecasts


def get_latest_energy_prices():
    """获取最新的能源价格"""
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM energy_prices ORDER BY datetime DESC LIMIT 1")
    row = cur.fetchone()
    conn.close()
    return row


def get_lag_values(province, target_dt):
    """获取滞后特征: 前1天/2天/7天的电价和负荷 + 滚动均值"""
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)

    # 前1天/2天/7天
    for label, days_offset in [("prev1", 1), ("prev2", 2), ("prev7", 7)]:
        prev_dt = target_dt - timedelta(days=days_offset)
        cur.execute("""
            SELECT price, load_mw FROM electricity_data
            WHERE province=%s AND datetime <= %s
            ORDER BY datetime DESC LIMIT 1
        """, (province, prev_dt.strftime("%Y-%m-%d %H:%M:%S")))
        globals()[f"row_{label}"] = cur.fetchone()

    # 滚动均值: target_dt之前96条记录的均值
    cur.execute("""
        SELECT AVG(load_mw) as avg_load, AVG(price) as avg_price
        FROM (
            SELECT load_mw, price FROM electricity_data
            WHERE province=%s AND datetime < %s AND load_mw IS NOT NULL
            ORDER BY datetime DESC LIMIT 96
        ) as recent
    """, (province, target_dt.strftime("%Y-%m-%d %H:%M:%S")))
    rolling_row = cur.fetchone()

    # 省份专属特征 - 最新值
    if province == "广东":
        cur.execute("""
            SELECT tie_line_mw, maintenance_capacity_mw, maintenance_count
            FROM electricity_data
            WHERE province=%s AND tie_line_mw IS NOT NULL
            ORDER BY datetime DESC LIMIT 1
        """, (province,))
    else:
        cur.execute("""
            SELECT declared_load
            FROM electricity_data
            WHERE province=%s AND declared_load IS NOT NULL
            ORDER BY datetime DESC LIMIT 1
        """, (province,))
    prov_row = cur.fetchone()

    conn.close()

    result = {
        "price_lag1": float(row_prev1["price"]) if row_prev1 and row_prev1["price"] else 0,
        "price_lag2": float(row_prev2["price"]) if row_prev2 and row_prev2["price"] else 0,
        "price_lag7": float(row_prev7["price"]) if row_prev7 and row_prev7["price"] else 0,
        "load_lag1": float(row_prev1["load_mw"]) if row_prev1 and row_prev1["load_mw"] else 0,
        "load_lag2": float(row_prev2["load_mw"]) if row_prev2 and row_prev2["load_mw"] else 0,
        "load_lag7": float(row_prev7["load_mw"]) if row_prev7 and row_prev7["load_mw"] else 0,
        "load_rolling_mean_96": float(rolling_row["avg_load"]) if rolling_row and rolling_row["avg_load"] else 0,
        "price_rolling_mean_96": float(rolling_row["avg_price"]) if rolling_row and rolling_row["avg_price"] else 0,
    }

    if province == "广东" and prov_row:
        result["tie_line_mw"] = float(prov_row["tie_line_mw"] or 0)
        result["maintenance_capacity_mw"] = float(prov_row["maintenance_capacity_mw"] or 0)
        result["maintenance_count"] = float(prov_row["maintenance_count"] or 0)
    elif province == "海南" and prov_row:
        result["declared_load"] = float(prov_row["declared_load"] or 0)

    return result


def predict_day(target_date, province):
    """预测目标日期24小时的电价和负荷"""
    print(f"\n{'='*60}")
    print(f"  {province} - {target_date} 24小时预测")
    print(f"{'='*60}")

    # 1. 获取天气预报
    print(f"  正在获取{province}天气预报...")
    weather_forecasts = fetch_weather_forecast(province, target_date)
    print(f"  天气预报获取成功 ({len(weather_forecasts)}小时)")

    # 2. 获取能源价格
    prices = get_latest_energy_prices()

    # 3. 加载模型
    load_model = joblib.load(MODELS[(province, "load_mw")])
    price_model = joblib.load(MODELS[(province, "price")])
    load_features = FEATURE_MAP[(province, "load_mw")]
    price_features = FEATURE_MAP[(province, "price")]

    # 4. 逐小时预测
    results = []
    target_dt = datetime.strptime(target_date, "%Y-%m-%d")

    for hour in range(24):
        dt = target_dt.replace(hour=hour)
        weather = weather_forecasts[hour]

        # 构建特征
        features = {}
        for col in ["temperature", "humidity", "apparent_temp", "wind_speed",
                    "wind_direction", "solar_rad", "dni", "precipitation"]:
            features[col] = float(weather.get(col) or 0)

        # 能源价格
        for col in ["carbon_price_cea", "carbon_price_gdea", "gas_price_jkm", "gas_price_hh"]:
            features[col] = float(prices.get(col) or 0) if prices else 0

        # 节假日
        is_hol, is_pre, is_post, hol_name = get_holiday_info(dt)
        features["is_holiday"] = is_hol
        features["is_pre_holiday"] = is_pre
        features["is_post_holiday"] = is_post

        # 新能源出力
        cap = CAPACITY[province]
        features["solar_power"] = estimate_solar_power(
            features["solar_rad"], features["dni"], cap["solar_mw"])
        features["wind_power"] = estimate_wind_power(
            features["wind_speed"], cap["wind_mw"])

        # 省份专属 + 滞后特征
        lag = get_lag_values(province, dt)
        features.update(lag)

        # 时间特征 (使用浮点hour, 与训练一致)
        features["hour"] = float(hour)
        features["dayofweek"] = dt.weekday()
        features["month"] = dt.month
        # 周期编码特征
        features["hour_sin"] = np.sin(2 * np.pi * hour / 24)
        features["hour_cos"] = np.cos(2 * np.pi * hour / 24)
        features["dayofweek_sin"] = np.sin(2 * np.pi * dt.weekday() / 7)
        features["dayofweek_cos"] = np.cos(2 * np.pi * dt.weekday() / 7)
        features["month_sin"] = np.sin(2 * np.pi * dt.month / 12)
        features["month_cos"] = np.cos(2 * np.pi * dt.month / 12)
        features["is_peak_hour"] = 1 if (10 <= hour <= 12 or 19 <= hour <= 21) else 0

        # 先预测负荷
        load_X = pd.DataFrame([[features.get(f, 0) for f in load_features]], columns=load_features)
        pred_load = float(load_model.predict(load_X)[0])

        # 用预测负荷作为特征预测电价
        features["load_mw"] = pred_load
        price_X = pd.DataFrame([[features.get(f, 0) for f in price_features]], columns=price_features)
        pred_price = float(price_model.predict(price_X)[0])

        results.append({
            "hour": hour,
            "temperature": round(features["temperature"], 1),
            "solar_power": features["solar_power"],
            "wind_power": features["wind_power"],
            "predicted_load_mw": round(pred_load, 1),
            "predicted_price": round(pred_price, 2),
        })

    # 5. 打印结果
    print(f"\n  {'时间':>4s}  {'温度C':>6s}  {'光伏MW':>8s}  {'风电MW':>8s}  {'预测负荷MW':>12s}  {'预测电价':>8s}")
    print(f"  {'-'*56}")

    loads = [r["predicted_load_mw"] for r in results]
    prices = [r["predicted_price"] for r in results]

    for r in results:
        load_bar = "█" * int(r["predicted_load_mw"] / max(loads) * 20)
        price_marker = " ←峰电" if r["predicted_price"] == max(prices) else ""
        print(f"  {r['hour']:02d}:00  {r['temperature']:>6.1f}  {r['solar_power']:>8.1f}  {r['wind_power']:>8.1f}  {r['predicted_load_mw']:>12.1f}  {r['predicted_price']:>8.2f}{price_marker}")

    print(f"\n  负荷: 最高{max(loads):.0f}MW ({loads.index(max(loads)):02d}:00) / 最低{min(loads):.0f}MW ({loads.index(min(loads)):02d}:00) / 日均{np.mean(loads):.0f}MW")
    print(f"  电价: 最高{max(prices):.2f}元 ({prices.index(max(prices)):02d}:00) / 最低{min(prices):.2f}元 ({prices.index(min(prices)):02d}:00) / 日均{np.mean(prices):.2f}元")
    print(f"  峰谷差: {max(prices)-min(prices):.2f}元/MWh")

    return results


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")

    # 预测明天
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    print(f"预测日期: {tomorrow} (明天)")

    for province in ["广东", "海南"]:
        results = predict_day(tomorrow, province)

    print(f"\n{'='*60}")
    print("预测完成! 模型会随数据库更新自动优化, 可定期重训:")
    print("  python d:\\ai_project\\ml\\train.py")
    print(f"{'='*60}")
