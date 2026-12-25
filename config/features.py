import numpy as np
import pandas as pd

# 特征定义 - 基于数据库实际字段
# ================================

# 天气特征 (weather_data表, 省级)
WEATHER_FEATURES = [
    "temperature", "humidity", "apparent_temp",
    "wind_speed", "wind_direction",
    "solar_rad", "dni", "precipitation",
]

# 电力特征 (electricity_data表)
POWER_FEATURES = [
    "solar_power", "wind_power",
    "is_holiday", "is_pre_holiday", "is_post_holiday",
]

# 广东专属特征
GD_FEATURES = [
    "tie_line_mw", "maintenance_capacity_mw", "maintenance_count",
]

# 海南专属特征
HN_FEATURES = [
    "declared_load",
]

# 能源价格特征 (energy_prices表)
PRICE_FEATURES = [
    "carbon_price_cea", "carbon_price_gdea",
    "gas_price_jkm", "gas_price_hh",
]

# 时间衍生特征
TIME_FEATURES = ["hour", "dayofweek", "month"]

# 周期编码特征 (sin/cos变换, 让模型理解周期性)
CYCLICAL_FEATURES = [
    "hour_sin", "hour_cos",
    "dayofweek_sin", "dayofweek_cos",
    "month_sin", "month_cos",
]

# 峰谷时段标志 (10-12点/19-21点为峰时段)
PEAK_FEATURES = ["is_peak_hour"]

# 滞后特征 (训练时动态生成)
LAG_FEATURES = ["price_lag1", "price_lag2", "price_lag7", "load_lag1", "load_lag2", "load_lag7"]

# 滚动统计特征 (训练时动态生成, 预测时从数据库计算)
ROLLING_FEATURES = ["load_rolling_mean_96", "price_rolling_mean_96"]

# 滚动标准差特征 (捕捉波动性)
ROLLING_STD_FEATURES = ["load_rolling_std_96", "price_rolling_std_96"]

# 交互特征 (温湿度指数, 影响空调负荷)
INTERACTION_FEATURES = ["temp_humidity_index"]

# 负荷变化率特征 (捕捉需求趋势)
TREND_FEATURES = ["load_change_rate"]

# 峰谷时段标志 (10-12点/19-21点为峰时段, 0-6点为谷时段)
PEAK_FEATURES = ["is_peak_hour", "is_valley_hour"]

# 广东电价模型特征
GD_PRICE_FEATURES = (
    WEATHER_FEATURES + POWER_FEATURES + GD_FEATURES + PRICE_FEATURES
    + TIME_FEATURES + LAG_FEATURES + ["load_mw"]
    + CYCLICAL_FEATURES + PEAK_FEATURES + ROLLING_FEATURES
    + ROLLING_STD_FEATURES + INTERACTION_FEATURES + TREND_FEATURES
)

# 海南电价模型特征
HN_PRICE_FEATURES = (
    WEATHER_FEATURES + POWER_FEATURES + HN_FEATURES + PRICE_FEATURES
    + TIME_FEATURES + LAG_FEATURES + ["load_mw"]
    + CYCLICAL_FEATURES + PEAK_FEATURES + ROLLING_FEATURES
    + ROLLING_STD_FEATURES + INTERACTION_FEATURES + TREND_FEATURES
)

# 广东负荷模型特征 (不含load_mw自身,不含滞后价格)
GD_LOAD_FEATURES = (
    WEATHER_FEATURES + POWER_FEATURES + GD_FEATURES + PRICE_FEATURES
    + TIME_FEATURES + ["load_lag1", "load_lag2", "load_lag7"]
    + CYCLICAL_FEATURES + PEAK_FEATURES + ROLLING_FEATURES
    + ROLLING_STD_FEATURES + INTERACTION_FEATURES + TREND_FEATURES
)

# 海南负荷模型特征
HN_LOAD_FEATURES = (
    WEATHER_FEATURES + POWER_FEATURES + HN_FEATURES + PRICE_FEATURES
    + TIME_FEATURES + ["load_lag1", "load_lag2", "load_lag7"]
    + CYCLICAL_FEATURES + PEAK_FEATURES + ROLLING_FEATURES
    + ROLLING_STD_FEATURES + INTERACTION_FEATURES + TREND_FEATURES
)

# 预测目标
TARGETS = {
    "price": "实时电价 (元/MWh)",
    "load_mw": "统调负荷 (MW)",
}

DATETIME_COL = "datetime"

# 模型路径
import os
MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "models")
MODELS = {
    ("广东", "price"): os.path.join(MODEL_DIR, "price_model_gd.pkl"),
    ("海南", "price"): os.path.join(MODEL_DIR, "price_model_hn.pkl"),
    ("广东", "load_mw"): os.path.join(MODEL_DIR, "load_model_gd.pkl"),
    ("海南", "load_mw"): os.path.join(MODEL_DIR, "load_model_hn.pkl"),
}

# 各省+目标的特征列表
FEATURE_MAP = {
    ("广东", "price"): GD_PRICE_FEATURES,
    ("海南", "price"): HN_PRICE_FEATURES,
    ("广东", "load_mw"): GD_LOAD_FEATURES,
    ("海南", "load_mw"): HN_LOAD_FEATURES,
}


def add_cyclical_features(df):
    """添加周期编码特征 (sin/cos变换) + 峰谷标志

    训练和预测共用此函数, 确保特征一致性。
    使用浮点hour (如14.25表示14:15) 以支持15分钟粒度。
    """
    dt = pd.to_datetime(df["datetime"])
    hour_float = dt.dt.hour + dt.dt.minute / 60.0
    df["hour_sin"] = np.sin(2 * np.pi * hour_float / 24)
    df["hour_cos"] = np.cos(2 * np.pi * hour_float / 24)
    df["dayofweek_sin"] = np.sin(2 * np.pi * dt.dt.dayofweek / 7)
    df["dayofweek_cos"] = np.cos(2 * np.pi * dt.dt.dayofweek / 7)
    df["month_sin"] = np.sin(2 * np.pi * dt.dt.month / 12)
    df["month_cos"] = np.cos(2 * np.pi * dt.dt.month / 12)
    df["is_peak_hour"] = (((dt.dt.hour >= 10) & (dt.dt.hour <= 12)) |
                          ((dt.dt.hour >= 19) & (dt.dt.hour <= 21))).astype(int)
    df["is_valley_hour"] = ((dt.dt.hour >= 0) & (dt.dt.hour <= 6)).astype(int)
    return df
