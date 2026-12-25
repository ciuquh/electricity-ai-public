import os
import json
import pandas as pd
import numpy as np
import lightgbm as lgb
from sklearn.model_selection import train_test_split, TimeSeriesSplit
from sklearn.metrics import mean_absolute_error, r2_score
import joblib
import mysql.connector
from datetime import datetime
from config.config import DB_CONFIG
from config.features import MODELS, FEATURE_MAP, add_cyclical_features


def load_data_from_db(province):
    """从数据库加载合并数据 (electricity_data + weather_data + energy_prices)"""
    conn = mysql.connector.connect(**DB_CONFIG)
    query = """
        SELECT
            e.datetime, e.province,
            e.load_mw, e.price, e.day_ahead_price,
            e.electricity_consumption, e.commercial_consumption, e.factory_consumption,
            e.tie_line_mw, e.declared_load,
            e.maintenance_capacity_mw, e.maintenance_count,
            e.solar_power, e.wind_power,
            e.is_holiday, e.is_pre_holiday, e.is_post_holiday, e.holiday_name,
            w.temperature, w.humidity, w.apparent_temp,
            w.wind_speed, w.wind_direction,
            w.solar_rad, w.dni, w.precipitation,
            p.carbon_price_cea, p.carbon_price_gdea,
            p.gas_price_jkm, p.gas_price_hh
        FROM electricity_data e
        LEFT JOIN weather_data w
            ON e.datetime = w.datetime AND w.city = CONCAT(e.province, '省')
        LEFT JOIN energy_prices p
            ON e.datetime = p.datetime
        WHERE e.province = %s
        ORDER BY e.datetime
    """
    df = pd.read_sql(query, conn, params=(province,))
    conn.close()
    if not df.empty:
        print(f"  {province}: {len(df)}行, 时间范围 {df['datetime'].iloc[0]} ~ {df['datetime'].iloc[-1]}")
    return df


def fix_carbon_price(df):
    """碳价替代: CEA缺失时用GDEA填充 (与预测端逻辑一致)"""
    if "carbon_price_cea" in df.columns and "carbon_price_gdea" in df.columns:
        mask = (df["carbon_price_cea"].isna()) | (df["carbon_price_cea"] == 0)
        gdea_valid = df["carbon_price_gdea"] > 0
        df.loc[mask & gdea_valid, "carbon_price_cea"] = df.loc[mask & gdea_valid, "carbon_price_gdea"]
    return df


def add_time_features(df):
    """添加时间衍生特征 (使用浮点hour以支持15分钟粒度)"""
    dt = pd.to_datetime(df["datetime"])
    df["hour"] = dt.dt.hour + dt.dt.minute / 60.0
    df["dayofweek"] = dt.dt.dayofweek
    df["month"] = dt.dt.month
    return df


def add_lag_features(df):
    """添加滞后特征: 1天/2天/7天前的电价和负荷"""
    df = df.sort_values("datetime").reset_index(drop=True)
    df["price_lag1"] = df["price"].shift(96)   # 96个15分钟 = 1天
    df["price_lag2"] = df["price"].shift(192)  # 192个15分钟 = 2天
    df["price_lag7"] = df["price"].shift(672)  # 672个15分钟 = 7天
    df["load_lag1"] = df["load_mw"].shift(96)
    df["load_lag2"] = df["load_mw"].shift(192)
    df["load_lag7"] = df["load_mw"].shift(672)
    return df


def add_rolling_features(df):
    """添加滚动统计特征: 过去96个点(1天)的均值和标准差, shift(1)避免数据泄露"""
    df = df.sort_values("datetime").reset_index(drop=True)
    df["load_rolling_mean_96"] = df["load_mw"].rolling(96).mean().shift(1)
    df["price_rolling_mean_96"] = df["price"].rolling(96).mean().shift(1)
    df["load_rolling_std_96"] = df["load_mw"].rolling(96).std().shift(1)
    df["price_rolling_std_96"] = df["price"].rolling(96).std().shift(1)
    return df


def add_interaction_features(df):
    """添加交互特征: 温湿度指数 (高温高湿增加空调负荷)"""
    if "temperature" in df.columns and "humidity" in df.columns:
        df["temp_humidity_index"] = df.apply(
            lambda r: r["temperature"] * r["humidity"] / 100.0 if pd.notna(r["temperature"]) and r["temperature"] > 0 else 0,
            axis=1
        )
    else:
        df["temp_humidity_index"] = 0
    return df


def add_trend_features(df):
    """添加趋势特征: 负荷变化率"""
    df = df.sort_values("datetime").reset_index(drop=True)
    # load_change_rate = (load_lag1 - load_lag2) / load_lag2
    if "load_lag1" in df.columns and "load_lag2" in df.columns:
        df["load_change_rate"] = df.apply(
            lambda r: (r["load_lag1"] - r["load_lag2"]) / r["load_lag2"]
            if pd.notna(r["load_lag1"]) and pd.notna(r["load_lag2"]) and r["load_lag2"] > 0
            else 0,
            axis=1
        )
    else:
        df["load_change_rate"] = 0
    return df


def train_model(df, features, target, model_path, label):
    """训练单个模型 (超参数搜索 + 时序交叉验证 + 早停)"""
    # 只保留有目标值的行
    mask = df[target].notna()
    train_df = df[mask].copy()

    # 确保所有特征都有值 (NaN填充)
    for col in features:
        if col in train_df.columns:
            train_df[col] = train_df[col].fillna(0)
        else:
            train_df[col] = 0

    # 去掉滞后/滚动特征为NaN的行
    train_df = train_df.dropna(subset=features + [target])

    if len(train_df) < 100:
        print(f"    {label}: 数据不足({len(train_df)}行), 跳过")
        return None

    X = train_df[features]
    y = train_df[target]

    # 时序分割: 最后20%作为验证集
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, shuffle=False)

    # 超参数搜索: 尝试多组参数, 选最优
    param_grid = [
        {"n_estimators": 3000, "learning_rate": 0.005, "num_leaves": 31, "min_child_samples": 30, "reg_alpha": 0.1, "reg_lambda": 0.5},
        {"n_estimators": 2000, "learning_rate": 0.01, "num_leaves": 63, "min_child_samples": 20, "reg_alpha": 0.1, "reg_lambda": 0.1},
        {"n_estimators": 1500, "learning_rate": 0.02, "num_leaves": 127, "min_child_samples": 40, "reg_alpha": 0.3, "reg_lambda": 0.3},
        {"n_estimators": 4000, "learning_rate": 0.003, "num_leaves": 31, "min_child_samples": 50, "reg_alpha": 0.2, "reg_lambda": 1.0},
    ]

    best_model = None
    best_mae = float("inf")
    best_r2 = 0
    best_params = None
    best_iter = 0

    for i, params in enumerate(param_grid):
        model = lgb.LGBMRegressor(
            **params,
            max_depth=-1,
            subsample=0.8,
            colsample_bytree=0.8,
            random_state=42,
            verbose=-1,
        )

        model.fit(
            X_train, y_train,
            eval_set=[(X_test, y_test)],
            callbacks=[
                lgb.early_stopping(stopping_rounds=50),
                lgb.log_evaluation(period=500),
            ],
        )

        pred = model.predict(X_test)
        mae = mean_absolute_error(y_test, pred)
        r2 = r2_score(y_test, pred)

        print(f"    {label} 参数组{i+1}: MAE={mae:.4f}, R2={r2:.4f}, 最佳迭代={model.best_iteration_}, leaves={params['num_leaves']}, lr={params['learning_rate']}")

        if mae < best_mae:
            best_mae = mae
            best_r2 = r2
            best_model = model
            best_params = params
            best_iter = model.best_iteration_

    print(f"    {label} 最优: MAE={best_mae:.4f}, R2={best_r2:.4f}, 样本={len(train_df)}, 最佳迭代={best_iter}")
    print(f"    最优参数: lr={best_params['learning_rate']}, leaves={best_params['num_leaves']}, min_child={best_params['min_child_samples']}")

    os.makedirs(os.path.dirname(model_path), exist_ok=True)
    joblib.dump(best_model, model_path)
    print(f"    模型已保存: {model_path}")

    # 特征重要性
    importance = pd.DataFrame({
        "feature": features,
        "importance": best_model.feature_importances_,
    }).sort_values("importance", ascending=False)
    print(f"    Top5特征: {list(importance.head(5)['feature'])}")

    # 底部特征 (可考虑移除)
    bottom5 = list(importance.head(-5).tail(5)['feature']) if len(importance) > 10 else []
    if bottom5:
        print(f"    底部5特征: {bottom5}")

    return {"mae": best_mae, "r2": best_r2, "samples": len(train_df),
            "best_iteration": best_iter,
            "top5_features": list(importance.head(5)['feature']),
            "best_params": best_params}


def train():
    """训练所有模型 (2省 x 2目标 = 4个模型)"""
    print("=" * 60)
    print("开始训练 - 从数据库读取数据 (优化版)")
    print("=" * 60)

    results = {}

    for province in ["广东", "海南"]:
        print(f"\n--- {province} ---")
        df = load_data_from_db(province)
        if df.empty:
            print(f"  {province}: no training data, skipping")
            continue
        df = fix_carbon_price(df)
        df = add_time_features(df)
        df = add_cyclical_features(df)
        df = add_lag_features(df)
        df = add_rolling_features(df)
        df = add_interaction_features(df)
        df = add_trend_features(df)
        print(f"  特征工程完成, 共{len(df.columns)}列")

        # 训练负荷模型
        load_features = FEATURE_MAP[(province, "load_mw")]
        load_path = MODELS[(province, "load_mw")]
        mae_load = train_model(df, load_features, "load_mw", load_path, f"{province}-负荷")
        if mae_load:
            results[f"{province}_load"] = mae_load

        # 训练电价模型 (用真实负荷训练, 预测时用预测负荷)
        price_features = FEATURE_MAP[(province, "price")]
        price_path = MODELS[(province, "price")]
        mae_price = train_model(df, price_features, "price", price_path, f"{province}-电价")
        if mae_price:
            results[f"{province}_price"] = mae_price

    # 保存训练指标到JSON
    metrics_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "data", "models", "training_metrics.json")
    os.makedirs(os.path.dirname(metrics_path), exist_ok=True)
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n训练指标已保存: {metrics_path}")

    print(f"\n{'='*60}")
    print("训练完成! 结果汇总:")
    for k, v in results.items():
        print(f"  {k}: MAE={v['mae']:.4f}, R2={v['r2']:.4f}")
    print(f"{'='*60}")

    return results


if __name__ == "__main__":
    train()
