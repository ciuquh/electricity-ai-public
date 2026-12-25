import os
import re
import joblib
import pandas as pd
import numpy as np
import requests as req
from datetime import datetime, timedelta
from fastapi import APIRouter
from api.schemas import PredictSingleIn, PredictDayIn, PredictRangeIn, PredictTomorrowIn
from config.config import DB_CONFIG
from config.features import MODELS, FEATURE_MAP
import mysql.connector

router = APIRouter()

# ============ 工具函数 ============

def safe_float(val, default=0.0):
    """安全转换为float, 处理None/NaT/NaN/字符串"""
    if val is None or pd.isna(val):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default

# ============ 常量 ============

CITY_COORDS = {
    "广东": {"lat": 23.129, "lon": 113.264},
    "海南": {"lat": 19.200, "lon": 109.700},
}

# 乱码省份名映射表 (PowerShell GBK 编码导致的常见乱码)
# 当 PowerShell 5.1 在 GBK 系统下发送 UTF-8 中文时,API 可能收到乱码
PROVINCE_ALIAS = {
    "骞夸笢": "广东",  # "广东" UTF-8 字节被 GBK 解码后的乱码
    "娴峰崡": "海南",  # "海南" UTF-8 字节被 GBK 解码后的乱码
    "??": "广东",      # 未知编码损坏,默认用广东
    "????": "广东",
}


def normalize_province(province):
    """修正可能的乱码省份名"""
    if province in CITY_COORDS:
        return province
    if province in PROVINCE_ALIAS:
        corrected = PROVINCE_ALIAS[province]
        print(f"[省份修正] '{province}' -> '{corrected}'", flush=True)
        return corrected
    # 尝试模糊匹配: 如果省份名包含已知省份的部分字符
    for known in CITY_COORDS:
        if known in province or province in known:
            print(f"[省份模糊匹配] '{province}' -> '{known}'", flush=True)
            return known
    return province

CAPACITY = {
    "广东": {"wind_mw": 2000, "solar_mw": 3500},
    "海南": {"wind_mw": 2370, "solar_mw": 9870},
}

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

# 模型缓存 (避免每次请求重新加载)
_model_cache = {}


# ============ 历史数据查询 ============

def query_historical_single(province, dt):
    """查询单个时间点的历史实际数据 (从数据库)"""
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)

    # 查最近的历史记录 (允许15分钟误差)
    target_str = dt.strftime("%Y-%m-%d %H:%M:%S")
    cur.execute("""
        SELECT datetime, load_mw, price FROM electricity_data
        WHERE province=%s AND datetime <= %s
        AND (load_mw IS NOT NULL OR price IS NOT NULL)
        ORDER BY datetime DESC LIMIT 1
    """, (province, target_str))
    row = cur.fetchone()
    conn.close()

    if not row:
        return None

    # 检查时间差是否在合理范围内 (15分钟)
    db_dt = row["datetime"]
    if isinstance(db_dt, str):
        db_dt = pd.to_datetime(db_dt)
    diff_minutes = abs((db_dt - dt).total_seconds() / 60)
    if diff_minutes > 15:
        return None

    return {
        "datetime": row["datetime"].strftime("%Y-%m-%d %H:%M") if hasattr(row["datetime"], 'strftime') else str(row["datetime"]),
        "province": province,
        "data_source": "数据库历史实际值",
        "load_mw": safe_float(row["load_mw"]) if row["load_mw"] is not None else None,
        "price": safe_float(row["price"]) if row["price"] is not None else None,
        "temperature": None,
        "solar_power_mw": None,
        "wind_power_mw": None,
    }


def query_historical_day(province, date_str, interval):
    """查询某天全天历史实际数据"""
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)

    start_str = f"{date_str} 00:00:00"
    end_str = f"{date_str} 23:59:59"

    if interval == 15:
        cur.execute("""
            SELECT datetime, load_mw, price FROM electricity_data
            WHERE province=%s AND datetime BETWEEN %s AND %s
            AND (load_mw IS NOT NULL OR price IS NOT NULL)
            ORDER BY datetime
        """, (province, start_str, end_str))
    else:
        # 60分钟间隔,只取整点
        cur.execute("""
            SELECT datetime, load_mw, price FROM electricity_data
            WHERE province=%s AND datetime BETWEEN %s AND %s
            AND MINUTE(datetime)=0
            AND (load_mw IS NOT NULL OR price IS NOT NULL)
            ORDER BY datetime
        """, (province, start_str, end_str))

    rows = cur.fetchall()
    conn.close()

    if not rows:
        return None

    results = []
    for r in rows:
        results.append({
            "datetime": r["datetime"].strftime("%Y-%m-%d %H:%M") if hasattr(r["datetime"], 'strftime') else str(r["datetime"]),
            "load_mw": safe_float(r["load_mw"]) if r["load_mw"] is not None else None,
            "price": safe_float(r["price"]) if r["price"] is not None else None,
        })

    loads = [r["load_mw"] for r in results if r["load_mw"] is not None]
    prices = [r["price"] for r in results if r["price"] is not None]

    return {
        "date": date_str,
        "province": province,
        "data_source": "数据库历史实际值",
        "interval_minutes": interval,
        "summary": {
            "load_avg": round(sum(loads) / len(loads), 1) if loads else None,
            "load_max": round(max(loads), 1) if loads else None,
            "load_min": round(min(loads), 1) if loads else None,
            "price_avg": round(sum(prices) / len(prices), 2) if prices else None,
            "price_max": round(max(prices), 2) if prices else None,
            "price_min": round(min(prices), 2) if prices else None,
            "count": len(results),
        },
        "predictions": results,
    }


def is_past_date(date_str, max_past_days=365):
    """判断日期是否是过去日期 (且在数据库合理范围内)"""
    try:
        parsed = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return False
    today = datetime.now().date()
    days_diff = (parsed - today).days
    # 过去日期且不超过max_past_days天
    return -max_past_days <= days_diff < 0


# ============ 日期解析 ============

def validate_date(result, today, original_str):
    """校验解析后的日期是否合理, 不合理则返回明天

    过去日期不修正 (交给历史查询处理), 只修正未来过远的日期
    """
    try:
        parsed = datetime.strptime(result, "%Y-%m-%d").date()
    except ValueError:
        return result

    days_diff = (parsed - today).days
    # 只修正超过16天后的未来日期(Open-Meteo预报上限) -> 视为LLM误判
    # 过去日期不修正, 交给 is_past_date -> query_historical 处理
    if days_diff > 16:
        tomorrow = (today + timedelta(days=1)).strftime("%Y-%m-%d")
        print(f"[日期] 警告: 解析日期 '{result}'(来自'{original_str}') "
              f"距今天{days_diff}天, 超出预报范围(>+16天), 改用明天: {tomorrow}", flush=True)
        return tomorrow
    return result


def parse_date(date_str):
    """解析自然语言日期, 返回 YYYY-MM-DD 格式

    支持: 明天, 后天, 大后天, 今天, today, tomorrow, 2026-07-16, 7月16号
    内置日期合理性校验: 超出[-30天, +16天]范围的日期自动修正为明天
    """
    date_str = date_str.strip()
    today = datetime.now().date()

    # 中文自然语言
    if date_str in ("明天", "明日", "tomorrow", "下一天"):
        return (today + timedelta(days=1)).strftime("%Y-%m-%d")
    if date_str in ("后天", "后日"):
        return (today + timedelta(days=2)).strftime("%Y-%m-%d")
    if date_str in ("大后天", "大后日"):
        return (today + timedelta(days=3)).strftime("%Y-%m-%d")
    if date_str in ("今天", "今日", "today"):
        return today.strftime("%Y-%m-%d")
    if date_str in ("昨天", "昨日", "yesterday"):
        return (today - timedelta(days=1)).strftime("%Y-%m-%d")

    # N天后
    m = re.match(r'(\d+)\s*天[后以]', date_str)
    if m:
        n = int(m.group(1))
        return (today + timedelta(days=n)).strftime("%Y-%m-%d")

    # 标准格式 YYYY-MM-DD
    try:
        result = datetime.strptime(date_str, "%Y-%m-%d").strftime("%Y-%m-%d")
        return validate_date(result, today, date_str)
    except ValueError:
        pass

    # M月D号 / M月D日
    m = re.match(r'(\d{1,2})月(\d{1,2})[号日]?', date_str)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year
        result = f"{year}-{month:02d}-{day:02d}"
        return validate_date(result, today, date_str)

    # 直接传日期数字 如 0716
    m = re.match(r'^(\d{2})(\d{2})$', date_str)
    if m:
        result = f"{today.year}-{m.group(1)}-{m.group(2)}"
        return validate_date(result, today, date_str)

    raise ValueError(f"无法解析日期: {date_str}")


# ============ 辅助函数 ============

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
    irradiance = max(safe_float(solar_rad), 0)
    if irradiance == 0 and dni:
        irradiance = safe_float(dni) * 0.5
    return round(capacity_mw * min(irradiance / 1000.0, 1.0) * 0.80, 2)


def estimate_wind_power(wind_speed, capacity_mw):
    v = safe_float(wind_speed)
    if v < 3.0 or v > 25.0:
        return 0.0
    elif v >= 12.0:
        return round(capacity_mw * 0.95, 2)
    else:
        ratio = ((v - 3.0) ** 2) / 81.0
        return round(capacity_mw * ratio * 0.95, 2)


def get_model(province, target):
    """获取模型 (带缓存)"""
    key = (province, target)
    if key not in _model_cache:
        path = MODELS[key]
        if not os.path.exists(path):
            return None
        _model_cache[key] = joblib.load(path)
    return _model_cache[key]


def fetch_weather_forecast(province, start_date, end_date):
    """从Open-Meteo获取天气预报, 失败用数据库最近天气"""
    # 修正可能的乱码省份名 (PowerShell 编码问题)
    province = normalize_province(province)
    if province not in CITY_COORDS:
        raise ValueError(f"不支持的省份: '{province}', 当前支持: {list(CITY_COORDS.keys())}")
    coords = CITY_COORDS[province]
    print(f"[天气API] 请求参数: province={province}, start_date={start_date}, end_date={end_date}", flush=True)

    try:
        session = req.Session()
        session.trust_env = False
        params = {
            "latitude": coords["lat"],
            "longitude": coords["lon"],
            "hourly": "temperature_2m,relative_humidity_2m,apparent_temperature,"
                      "wind_speed_10m,wind_direction_10m,precipitation,"
                      "shortwave_radiation,direct_normal_irradiance",
            "timezone": "Asia/Shanghai",
            "start_date": start_date,
            "end_date": end_date,
        }
        res = session.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=30)
        data = res.json()
        if "hourly" not in data:
            print(f"[天气API] Open-Meteo响应异常: status={res.status_code}, keys={list(data.keys())}, reason={data.get('reason', 'N/A')}", flush=True)
            raise KeyError(f"hourly not in response: {data.get('reason', str(data)[:200])}")
        hourly = data["hourly"]
        times = pd.to_datetime(hourly["time"])
        df = pd.DataFrame({
            "datetime": times,
            "temperature": hourly["temperature_2m"],
            "humidity": hourly["relative_humidity_2m"],
            "apparent_temp": hourly["apparent_temperature"],
            "wind_speed": hourly["wind_speed_10m"],
            "wind_direction": hourly["wind_direction_10m"],
            "solar_rad": hourly["shortwave_radiation"],
            "dni": hourly["direct_normal_irradiance"],
            "precipitation": hourly["precipitation"],
        })
        return df, "Open-Meteo API"
    except Exception as e:
        print(f"[天气API] Open-Meteo获取失败: {type(e).__name__}: {e}", flush=True)

    # 降级: 数据库取最近天气
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)
    city = f"{province}省"
    cur.execute("""
        SELECT * FROM weather_data WHERE city=%s ORDER BY datetime DESC LIMIT 96
    """, (city,))
    rows = cur.fetchall()
    conn.close()

    if not rows:
        return pd.DataFrame(), "无数据"

    df = pd.DataFrame(rows)
    df["datetime"] = pd.to_datetime(df["datetime"])
    # 确保数值列为numeric类型 (数据库可能返回object/str类型)
    numeric_cols = ["temperature", "humidity", "apparent_temp",
                    "wind_speed", "wind_direction", "solar_rad", "dni", "precipitation"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    cols = ["datetime", "temperature", "humidity", "apparent_temp",
            "wind_speed", "wind_direction", "solar_rad", "dni", "precipitation"]
    return df[cols], "数据库近似"


def interpolate_weather_to_15min(weather_df, start_dt, end_dt):
    """将小时级天气插值到15分钟粒度"""
    # 生成15分钟时间轴
    time_range = pd.date_range(start=start_dt, end=end_dt, freq="15min")
    df = weather_df.set_index("datetime")
    # 安全措施: 确保数值列为numeric类型
    for col in df.columns:
        if col != "datetime":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    # 线性插值
    df = df.reindex(df.index.union(time_range))
    df = df.interpolate(method="time")
    df = df.loc[time_range].reset_index().rename(columns={"index": "datetime"})
    # 夜间辐照度强制为0
    for idx, row in df.iterrows():
        h = row["datetime"].hour
        if h < 6 or h >= 19:
            df.at[idx, "solar_rad"] = 0
            df.at[idx, "dni"] = 0
        elif h == 6:
            ratio = row["datetime"].minute / 60.0
            df.at[idx, "solar_rad"] *= ratio
            df.at[idx, "dni"] *= ratio
        elif h == 18:
            ratio = 1 - row["datetime"].minute / 60.0
            df.at[idx, "solar_rad"] *= ratio
            df.at[idx, "dni"] *= ratio
    return df


def preload_recent_data(province, max_rows=800):
    """预加载最新的电力数据, 用于计算滞后和滚动特征 (一次查询, 多次使用)
    注意: 不用日期过滤, 而是直接取最新N条记录, 避免数据库数据滞后导致查不到数据
    800条 ≈ 8天的15分钟数据
    """
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT datetime, price, load_mw FROM (
            SELECT datetime, price, load_mw FROM electricity_data
            WHERE province=%s AND (price IS NOT NULL OR load_mw IS NOT NULL)
            ORDER BY datetime DESC LIMIT %s
        ) AS recent ORDER BY datetime
    """, (province, max_rows))
    rows = cur.fetchall()
    conn.close()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["datetime"] = pd.to_datetime(df["datetime"])
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["load_mw"] = pd.to_numeric(df["load_mw"], errors="coerce")
    return df


def get_dynamic_features(province, target_dt, recent_df):
    """从预加载数据计算滞后和滚动特征 (每个时间点独立计算)"""
    result = {
        "price_lag1": 0, "price_lag2": 0, "price_lag7": 0,
        "load_lag1": 0, "load_lag2": 0, "load_lag7": 0,
        "load_rolling_mean_96": 0, "price_rolling_mean_96": 0,
        "load_rolling_std_96": 0, "price_rolling_std_96": 0,
        "load_change_rate": 0,
    }
    if recent_df.empty:
        return result

    # 滞后特征: 找到target_dt - N天前最近的记录
    lag_values = {}
    for days_offset, lag_prefix in [(1, "lag1"), (2, "lag2"), (7, "lag7")]:
        target = target_dt - timedelta(days=days_offset)
        mask = recent_df["datetime"] <= target
        if mask.any():
            row = recent_df[mask].iloc[-1]
            result[f"price_{lag_prefix}"] = safe_float(row["price"])
            result[f"load_{lag_prefix}"] = safe_float(row["load_mw"])
            lag_values[lag_prefix] = row

    # 负荷变化率: (load_lag1 - load_lag2) / load_lag2
    if result["load_lag2"] > 0:
        result["load_change_rate"] = (result["load_lag1"] - result["load_lag2"]) / result["load_lag2"]

    # 滚动均值和标准差: target_dt之前96条记录
    mask = recent_df["datetime"] < target_dt
    recent_before = recent_df[mask].tail(96)
    if len(recent_before) > 0:
        result["load_rolling_mean_96"] = safe_float(recent_before["load_mw"].mean())
        result["price_rolling_mean_96"] = safe_float(recent_before["price"].mean())
        result["load_rolling_std_96"] = safe_float(recent_before["load_mw"].std()) if len(recent_before) > 1 else 0
        result["price_rolling_std_96"] = safe_float(recent_before["price"].std()) if len(recent_before) > 1 else 0

    return result


def get_static_features(province, dt_str):
    """从数据库获取能源价格、省份专属特征 (滞后/滚动特征由get_dynamic_features处理)"""
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor(dictionary=True)

    # 能源价格 (最新)
    cur.execute("SELECT * FROM energy_prices ORDER BY datetime DESC LIMIT 1")
    prices = cur.fetchone()

    # 省份专属特征
    if province == "广东":
        cur.execute("""
            SELECT tie_line_mw, maintenance_capacity_mw, maintenance_count
            FROM electricity_data WHERE province=%s AND tie_line_mw IS NOT NULL
            ORDER BY datetime DESC LIMIT 1
        """, (province,))
    else:
        cur.execute("""
            SELECT declared_load FROM electricity_data
            WHERE province=%s AND declared_load IS NOT NULL
            ORDER BY datetime DESC LIMIT 1
        """, (province,))
    prov_row = cur.fetchone()

    conn.close()

    result = {}
    # 能源价格 (None值用合理默认值填充, 避免模型把0当真实值)
    cea = safe_float(prices.get("carbon_price_cea")) if prices else 0
    gdea = safe_float(prices.get("carbon_price_gdea")) if prices else 0
    # CEA碳价经常缺失, 用GDEA替代 (两者相关性高)
    if cea == 0 and gdea > 0:
        cea = gdea
    result["carbon_price_cea"] = cea
    result["carbon_price_gdea"] = gdea
    result["gas_price_jkm"] = safe_float(prices.get("gas_price_jkm")) if prices else 0
    result["gas_price_hh"] = safe_float(prices.get("gas_price_hh")) if prices else 0

    # 省份专属
    if province == "广东" and prov_row:
        result["tie_line_mw"] = safe_float(prov_row["tie_line_mw"])
        result["maintenance_capacity_mw"] = safe_float(prov_row["maintenance_capacity_mw"])
        result["maintenance_count"] = safe_float(prov_row["maintenance_count"])
    elif province == "海南" and prov_row:
        result["declared_load"] = safe_float(prov_row["declared_load"])

    return result


def build_single_features(weather_row, province, dt, static_features, dynamic_features=None):
    """为一个时间点构建完整特征 (含周期编码)"""
    features = {}

    # 天气
    for col in ["temperature", "humidity", "apparent_temp", "wind_speed",
                "wind_direction", "solar_rad", "dni", "precipitation"]:
        val = weather_row.get(col)
        features[col] = 0.0 if val is None or pd.isna(val) else float(val)

    # 静态特征 (能源价格、省份专属)
    features.update(static_features)

    # 动态特征 (滞后、滚动均值)
    if dynamic_features:
        features.update(dynamic_features)

    # 节假日
    is_hol, is_pre, is_post, _ = get_holiday_info(dt)
    features["is_holiday"] = is_hol
    features["is_pre_holiday"] = is_pre
    features["is_post_holiday"] = is_post

    # 新能源出力
    cap = CAPACITY[province]
    features["solar_power"] = estimate_solar_power(
        features["solar_rad"], features["dni"], cap["solar_mw"])
    features["wind_power"] = estimate_wind_power(
        features["wind_speed"], cap["wind_mw"])

    # 时间特征 (使用浮点hour, 与训练一致)
    hour_float = dt.hour + dt.minute / 60.0
    features["hour"] = hour_float
    features["dayofweek"] = dt.weekday()
    features["month"] = dt.month

    # 周期编码特征
    features["hour_sin"] = np.sin(2 * np.pi * hour_float / 24)
    features["hour_cos"] = np.cos(2 * np.pi * hour_float / 24)
    features["dayofweek_sin"] = np.sin(2 * np.pi * dt.weekday() / 7)
    features["dayofweek_cos"] = np.cos(2 * np.pi * dt.weekday() / 7)
    features["month_sin"] = np.sin(2 * np.pi * dt.month / 12)
    features["month_cos"] = np.cos(2 * np.pi * dt.month / 12)
    features["is_peak_hour"] = 1 if (10 <= dt.hour <= 12 or 19 <= dt.hour <= 21) else 0
    features["is_valley_hour"] = 1 if (0 <= dt.hour <= 6) else 0

    # 交互特征: 温湿度指数 (高温高湿增加空调负荷)
    temp = features.get("temperature", 0)
    humid = features.get("humidity", 0)
    features["temp_humidity_index"] = temp * humid / 100.0 if temp > 0 else 0

    return features


def run_prediction(weather_df, province, start_dt, end_dt, interval):
    """核心预测: 对时间轴上每个点预测负荷+电价"""
    # 按时间范围过滤天气数据
    start_filter = start_dt.replace(minute=0, second=0, microsecond=0)
    end_filter = end_dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    mask = (weather_df["datetime"] >= start_filter) & (weather_df["datetime"] <= end_filter)
    weather_filtered = weather_df[mask].copy()
    if weather_filtered.empty:
        weather_filtered = weather_df.copy()

    # 插值到目标粒度
    if interval == 15:
        weather_15 = interpolate_weather_to_15min(weather_filtered, start_dt, end_dt)
    else:
        # 60分钟粒度: 直接用整点数据
        if start_dt == end_dt:
            # 单点预测: 找最接近的整点
            target_hour = start_dt.replace(minute=0, second=0, microsecond=0)
            exact = weather_filtered[weather_filtered["datetime"] == target_hour]
            if not exact.empty:
                weather_15 = exact
            else:
                # 取最近的行
                diffs = (weather_filtered["datetime"] - target_hour).abs()
                weather_15 = weather_filtered.loc[diffs.idxmin():diffs.idxmin()]
        else:
            # 范围: 过滤到整点
            mask2 = (weather_filtered["datetime"] >= start_dt.replace(minute=0)) & \
                    (weather_filtered["datetime"] <= end_dt.replace(minute=0))
            weather_15 = weather_filtered[mask2]

    if weather_15.empty:
        return {"error": "天气数据不足"}

    # 预加载最近数据 (一次查询)
    recent_df = preload_recent_data(province)
    # 静态特征 (能源价格、省份专属)
    static = get_static_features(province, start_dt.strftime("%Y-%m-%d %H:%M:%S"))

    # 加载模型
    load_model = get_model(province, "load_mw")
    price_model = get_model(province, "price")
    if load_model is None or price_model is None:
        return {"error": f"模型未训练, 请先运行: python ml/train.py"}

    load_features = FEATURE_MAP[(province, "load_mw")]
    price_features = FEATURE_MAP[(province, "price")]

    results = []

    for _, wrow in weather_15.iterrows():
        dt = wrow["datetime"]
        if isinstance(dt, str):
            dt = pd.to_datetime(dt)

        # 动态特征 (滞后、滚动均值) - 每个时间点独立计算
        dynamic = get_dynamic_features(province, dt, recent_df)
        features = build_single_features(wrow, province, dt, static, dynamic)

        # 预测负荷
        load_X = pd.DataFrame([[features.get(f, 0) for f in load_features]],
                              columns=load_features)
        pred_load = float(load_model.predict(load_X)[0])

        # 用预测负荷作为特征预测电价
        features["load_mw"] = pred_load
        price_X = pd.DataFrame([[features.get(f, 0) for f in price_features]],
                               columns=price_features)
        pred_price = float(price_model.predict(price_X)[0])

        results.append({
            "datetime": dt.strftime("%Y-%m-%d %H:%M"),
            "temperature": round(safe_float(wrow.get("temperature")), 1),
            "solar_power_mw": features["solar_power"],
            "wind_power_mw": features["wind_power"],
            "predicted_load_mw": round(pred_load, 1),
            "predicted_price": round(pred_price, 2),
        })

    return results


def summarize(results):
    """生成统计摘要 (含天气、光伏、风电)"""
    if not results or isinstance(results, dict):
        return {}
    loads = [r["predicted_load_mw"] for r in results]
    prices = [r["predicted_price"] for r in results]
    temps = [r.get("temperature", 0) for r in results if r.get("temperature") is not None]
    solar = [r.get("solar_power_mw", 0) for r in results]
    wind = [r.get("wind_power_mw", 0) for r in results]

    return {
        "total_points": len(results),
        "load_max_mw": round(max(loads), 1),
        "load_min_mw": round(min(loads), 1),
        "load_avg_mw": round(np.mean(loads), 1),
        "load_peak_time": results[loads.index(max(loads))]["datetime"],
        "load_valley_time": results[loads.index(min(loads))]["datetime"],
        "price_max": round(max(prices), 2),
        "price_min": round(min(prices), 2),
        "price_avg": round(np.mean(prices), 2),
        "price_peak_time": results[prices.index(max(prices))]["datetime"],
        "price_valley_time": results[prices.index(min(prices))]["datetime"],
        "price_spread": round(max(prices) - min(prices), 2),
        "temp_max": round(max(temps), 1) if temps else None,
        "temp_min": round(min(temps), 1) if temps else None,
        "temp_avg": round(np.mean(temps), 1) if temps else None,
        "solar_max_mw": round(max(solar), 1) if solar else 0,
        "solar_total_mwh": round(sum(s * 0.25 for s in solar), 1) if solar else 0,
        "wind_max_mw": round(max(wind), 1) if wind else 0,
        "wind_total_mwh": round(sum(w * 0.25 for w in wind), 1) if wind else 0,
    }


REPRESENTATIVE_HOURS = [0, 6, 9, 12, 15, 18, 21, 23]


def build_representative_points(results):
    """从96个数据点中提取8个代表时段 (00:00/06:00/09:00/12:00/15:00/18:00/21:00/23:00)"""
    if not results or isinstance(results, dict):
        return []
    rep = []
    for hour in REPRESENTATIVE_HOURS:
        target_prefix = f"{hour:02d}:00"
        # 找到该小时最接近的数据点
        best = None
        best_diff = 999
        for r in results:
            dt_str = r.get("datetime", "")
            if target_prefix in dt_str:
                rep.append(r)
                best = None
                break
            # 找最接近的
            if len(dt_str) >= 16:
                try:
                    h = int(dt_str[11:13])
                    m = int(dt_str[14:16])
                    diff = abs(h - hour) * 60 + m
                    if diff < best_diff:
                        best_diff = diff
                        best = r
                except (ValueError, IndexError):
                    pass
        if best and len(rep) < len(REPRESENTATIVE_HOURS):
            # 只有在没找到精确匹配时才用近似
            if not any(target_prefix in r.get("datetime", "") for r in rep):
                rep.append(best)
    return rep


def build_text_summary(results, province, date_str=None):
    """生成LLM可直接使用的预格式化文本摘要"""
    if not results or isinstance(results, dict):
        return ""
    s = summarize(results)
    rep = build_representative_points(results)

    date_label = date_str if date_str else results[0].get("datetime", "")[:10]

    lines = []
    lines.append(f"📅 预测日期：{date_label}")
    lines.append(f"📍 省份：{province}")
    lines.append(f"⚡ 峰值电价：{s['price_peak_time'][11:16] if len(s['price_peak_time']) > 10 else s['price_peak_time']} {s['price_max']}元/MWh | 谷值电价：{s['price_valley_time'][11:16] if len(s['price_valley_time']) > 10 else s['price_valley_time']} {s['price_min']}元/MWh | 峰谷差：{s['price_spread']}元/MWh")
    lines.append(f"📊 平均电价：{s['price_avg']}元/MWh | 最高负荷：{s['load_max_mw']} MW | 最低负荷：{s['load_min_mw']} MW")
    if s.get("temp_max") is not None:
        lines.append(f"🌤 天气：最高{s['temp_max']}°C 最低{s['temp_min']}°C | 光伏峰值{s['solar_max_mw']}MW | 风电峰值{s['wind_max_mw']}MW")

    lines.append("")
    lines.append("| 时间 | 电价(元/MWh) | 负荷(MW) | 温度(°C) | 光伏(MW) | 风电(MW) |")
    lines.append("|------|-------------|---------|---------|---------|---------|")
    for r in rep:
        dt_str = r.get("datetime", "")
        time_str = dt_str[11:16] if len(dt_str) > 14 else dt_str
        lines.append(f"| {time_str} | {r.get('predicted_price', 'N/A')} | {r.get('predicted_load_mw', 'N/A')} | {r.get('temperature', 'N/A')} | {r.get('solar_power_mw', 'N/A')} | {r.get('wind_power_mw', 'N/A')} |")

    lines.append("")
    lines.append(f"分析：今日电价峰谷差{s['price_spread']}元/MWh，负荷波动范围{s['load_max_mw'] - s['load_min_mw']}MW。"
                 f"光伏峰值{s['solar_max_mw']}MW，风电峰值{s['wind_max_mw']}MW。"
                 f"建议在谷值时段安排大功率用电，峰值时段减少非必要负荷。")

    return "\n".join(lines)


def build_hourly_points(results):
    """从96个15分钟点中降采样为24个整点数据 (每4个取第1个)"""
    if not results or isinstance(results, dict):
        return []
    hourly = []
    for i, r in enumerate(results):
        dt_str = r.get("datetime", "")
        # 取整点 :00 的点, 或每4个点取第1个
        if ":00" in dt_str or i % 4 == 0:
            hourly.append(r)
        if len(hourly) >= 24:
            break
    return hourly


def build_response(results, province, date_str=None, detail_level="summary",
                   interval=15, weather_source="", extra_fields=None):
    """统一构建API响应, 根据 detail_level 控制数据量

    detail_level 三档:
      - summary  (7b模型):  text_summary + representative_points(8) + summary, 无predictions
      - standard (14b-32b):  以上 + hourly_points(24), 仍无predictions
      - full     (70b+):    以上 + predictions(96), 完整数据供深度分析
    """
    if not results or isinstance(results, dict):
        return results if isinstance(results, dict) else {"error": "无预测结果"}

    base = {
        "province": province,
        "interval_minutes": interval,
        "weather_source": weather_source,
        "summary": summarize(results),
        "representative_points": build_representative_points(results),
        "text_summary": build_text_summary(results, province, date_str),
        "total_points": len(results),
    }

    if date_str:
        base["date"] = date_str

    if detail_level == "standard":
        base["hourly_points"] = build_hourly_points(results)
    elif detail_level == "full":
        base["hourly_points"] = build_hourly_points(results)
        base["predictions"] = results

    if extra_fields:
        base.update(extra_fields)

    return base


# ============ API接口 ============

@router.post("/tomorrow")
def predict_tomorrow(data: PredictTomorrowIn):
    """预测明天的电价和负荷, 无需传日期, 自动计算明天
    
    当用户说"明天电价"、"明天负荷"时调用此接口。
    返回96个15分钟粒度的预测点(00:00~23:45), 含峰值/谷值时间和峰谷差。
    """
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    start_dt = datetime.strptime(tomorrow, "%Y-%m-%d")
    end_dt = start_dt + timedelta(days=1) - timedelta(minutes=data.interval)

    # 修正省份名并验证
    province = normalize_province(data.province)
    if province not in CITY_COORDS:
        return {"error": f"不支持的省份: '{data.province}', 当前支持: 广东、海南"}

    weather_df, source = fetch_weather_forecast(province, tomorrow, tomorrow)
    if weather_df.empty:
        return {"error": "无法获取天气数据"}

    results = run_prediction(weather_df, province, start_dt, end_dt, data.interval)
    if isinstance(results, dict):
        return results

    return build_response(
        results, province, date_str=tomorrow,
        detail_level=data.detail_level, interval=data.interval,
        weather_source=source,
    )


@router.post("/single")
def predict_single(data: PredictSingleIn):
    """预测单个时间点的电价和负荷
    
    请求: {"datetime": "2026-07-16 14:30", "province": "广东"}
    datetime支持: 标准格式(2026-07-16 14:30) 或 自然语言(明天 14:30)
    """
    # 解析自然语言日期
    parts = data.datetime.strip().split()
    if len(parts) == 2:
        date_part, time_part = parts
        date_str = parse_date(date_part)
        time_str = time_part
    else:
        # 纯日期,默认0点
        date_str = parse_date(data.datetime)
        time_str = "00:00"
    print(f"[预测] 收到请求: datetime='{data.datetime}', province='{data.province}', 解析结果: date={date_str}, time={time_str}", flush=True)

    dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    # 过去日期: 查数据库历史实际值
    if is_past_date(date_str):
        print(f"[历史查询] 日期 {date_str} 是过去日期, 从数据库查询实际值", flush=True)
        result = query_historical_single(data.province, dt)
        if result:
            return result
        print(f"[历史查询] 数据库中无 {date_str} 的历史数据, 降级为预测", flush=True)

    weather_df, source = fetch_weather_forecast(data.province, date_str, date_str)
    if weather_df.empty:
        return {"error": "无法获取天气数据"}

    results = run_prediction(weather_df, data.province, dt, dt, 15)
    if isinstance(results, dict):
        return results

    return {
        "datetime": dt.strftime("%Y-%m-%d %H:%M"),
        "province": data.province,
        "weather_source": source,
        **results[0],
    }


@router.post("/day")
def predict_day(data: PredictDayIn):
    """预测某一天的电价和负荷 (96个点/15分钟 或 24个点/60分钟)
    
    date支持: 2026-07-16, 明天, 后天, 7月16号, today, tomorrow
    """
    date_str = parse_date(data.date)
    start_dt = datetime.strptime(date_str, "%Y-%m-%d")
    end_dt = start_dt + timedelta(days=1) - timedelta(minutes=data.interval)
    # 过去日期: 查数据库历史实际值
    if is_past_date(date_str):
        print(f"[历史查询] 日期 {date_str} 是过去日期, 从数据库查询实际值", flush=True)
        result = query_historical_day(data.province, date_str, data.interval)
        if result:
            return result
        print(f"[历史查询] 数据库中无 {date_str} 的历史数据, 降级为预测", flush=True)

    weather_df, source = fetch_weather_forecast(data.province, date_str, date_str)
    if weather_df.empty:
        return {"error": "无法获取天气数据"}

    results = run_prediction(weather_df, data.province, start_dt, end_dt, data.interval)
    if isinstance(results, dict):
        return results

    return build_response(
        results, data.province, date_str=date_str,
        detail_level=data.detail_level, interval=data.interval,
        weather_source=source,
    )


@router.post("/range")
def predict_range(data: PredictRangeIn):
    """预测日期范围内的电价和负荷 (每天按interval粒度)
    
    start_date/end_date支持: 2026-07-16, 明天, 后天, today, tomorrow
    """
    start_date_str = parse_date(data.start_date)
    end_date_str = parse_date(data.end_date)
    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d")
    end_date_dt = datetime.strptime(end_date_str, "%Y-%m-%d")
    last_dt = end_date_dt + timedelta(days=1) - timedelta(minutes=data.interval)

    weather_df, source = fetch_weather_forecast(data.province, start_date_str, end_date_str)
    if weather_df.empty:
        return {"error": "无法获取天气数据"}

    results = run_prediction(weather_df, data.province, start_dt, last_dt, data.interval)
    if isinstance(results, dict):
        return results

    # 按天分组统计
    daily_summary = {}
    daily_text = {}
    for r in results:
        day = r["datetime"][:10]
        if day not in daily_summary:
            daily_summary[day] = []
        daily_summary[day].append(r)

    daily_stats = {}
    for day, day_results in sorted(daily_summary.items()):
        daily_stats[day] = summarize(day_results)
        daily_text[day] = build_text_summary(day_results, data.province, day)

    return build_response(
        results, data.province,
        date_str=f"{start_date_str}~{end_date_str}",
        detail_level=data.detail_level, interval=data.interval,
        weather_source=source,
        extra_fields={
            "start_date": start_date_str,
            "end_date": end_date_str,
            "daily_summary": daily_stats,
            "daily_text_summary": daily_text,
        },
    )


@router.get("/models/status")
def model_status():
    """检查模型训练状态"""
    status = {}
    for (province, target), path in MODELS.items():
        exists = os.path.exists(path)
        size = os.path.getsize(path) / 1024 if exists else 0
        status[f"{province}_{target}"] = {
            "trained": exists,
            "path": path,
            "size_kb": round(size, 1),
        }
    return status
