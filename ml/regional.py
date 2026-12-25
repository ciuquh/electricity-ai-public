"""Forecast and evaluate one regional market with shared train/inference features."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from config.config import MODEL_DIR
from config.regions import TARGETS, Region
from database.regional import latest_actual, observations


def utc_slot(value: datetime, region: Region) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("datetime must include a UTC offset or Z")
    utc = value.astimezone(timezone.utc).replace(tzinfo=None)
    if utc.minute % region.interval_minutes != region.utc_grid_offset_minutes or utc.second or utc.microsecond:
        raise ValueError(
            f"datetime must align to the {region.interval_minutes}-minute UTC grid "
            f"with offset {region.utc_grid_offset_minutes} minutes"
        )
    return utc


def model_path(code: str) -> Path:
    return Path(MODEL_DIR) / "regional" / f"{code}.joblib"


def make_frame(rows, region: Region) -> pd.DataFrame:
    columns = ["datetime", *TARGETS, *region.factors]
    frame = pd.DataFrame(
        [(timestamp, load, price, *(factors.get(name) for name in region.factors))
         for timestamp, load, price, factors in rows],
        columns=columns,
    )
    frame["datetime"] = pd.to_datetime(frame["datetime"], utc=True)
    return frame.set_index("datetime").astype(float)


def feature_matrix(history, times, region: Region, target: str) -> pd.DataFrame:
    local = times.tz_convert(ZoneInfo(region.timezone))
    hour = local.hour + local.minute / 60
    features = pd.DataFrame({
        "hour_sin": np.sin(2 * np.pi * hour / 24),
        "hour_cos": np.cos(2 * np.pi * hour / 24),
        "weekday_sin": np.sin(2 * np.pi * local.dayofweek / 7),
        "weekday_cos": np.cos(2 * np.pi * local.dayofweek / 7),
        "year_sin": np.sin(2 * np.pi * local.dayofyear / 366),
        "year_cos": np.cos(2 * np.pi * local.dayofyear / 366),
        "utc_offset_hours": (local.tz_localize(None) - times.tz_localize(None)).total_seconds() / 3600,
    }, index=times)

    # Elapsed-time lags are at least as long as the forecast horizon.
    # Exact lookup keeps missing rows and DST transitions from shifting the lags.
    for days in (1, 2, 7):
        features[f"lag_{days}d"] = history[target].reindex(times - pd.Timedelta(days=days)).to_numpy()
    for name in region.factors:
        features[f"factor_{name}"] = history[name].reindex(times).to_numpy()
    return features


def scores(actual, predicted):
    errors = np.asarray(predicted) - np.asarray(actual)
    absolute_total = float(np.abs(actual).sum())
    return {
        "mae": float(np.abs(errors).mean()),
        "rmse": float(np.sqrt(np.square(errors).mean())),
        "wape_pct": float(100 * np.abs(errors).sum() / absolute_total) if absolute_total else None,
    }


def predict_target(model, features, target: str):
    predicted = model.predict(features)
    return np.maximum(predicted, 0) if target == "load_mw" else predicted


def train_target(frame, region: Region, target: str):
    rows = frame.loc[frame[target].notna()]
    minimum_samples = 21 * 24 * 60 // region.interval_minutes
    if len(rows) < minimum_samples:
        raise ValueError(f"{target} needs at least {minimum_samples} observed intervals (21 days)")
    features = feature_matrix(frame, rows.index, region, target)
    dates = rows.index.normalize().unique()
    first_validation = dates[int(len(dates) * 0.6)]
    first_test = dates[int(len(dates) * 0.8)]
    train = features.index < first_validation
    test = features.index >= first_test
    validation = ~(train | test)
    actual = rows[target]

    # Both baselines and LightGBM are scored on identical held-out timestamps.
    scored = test & features["lag_1d"].notna() & features["lag_7d"].notna()
    if not scored.any():
        raise ValueError(f"{target} has no comparable held-out rows; check gaps in the series")
    model = lgb.LGBMRegressor(
        n_estimators=500, learning_rate=0.05, num_leaves=24, random_state=42, n_jobs=2,
        verbosity=-1,
    )
    model.fit(
        features.loc[train], actual.loc[train],
        eval_set=[(features.loc[validation], actual.loc[validation])],
        callbacks=[lgb.early_stopping(30, verbose=False)],
    )

    scored_features = features.loc[scored]
    scored_actual = actual.loc[scored]
    importance = model.booster_.feature_importance(importance_type="gain")
    ranked = sorted(zip(features.columns, importance), key=lambda entry: entry[1], reverse=True)
    metrics = {
        "training_samples": int(train.sum()),
        "validation_samples": int(validation.sum()),
        "held_out_samples": int(test.sum()),
        "scored_samples": len(scored_actual),
        "test_start_utc": scored_actual.index[0].isoformat(),
        "test_end_utc": scored_actual.index[-1].isoformat(),
        "model": scores(scored_actual, predict_target(model, scored_features, target)),
        "previous_day": scores(scored_actual, scored_features["lag_1d"]),
        "previous_week": scores(scored_actual, scored_features["lag_7d"]),
        "top_features": [name for name, gain in ranked[:8] if gain > 0],
    }
    return model, metrics


def train_region(code: str, region: Region, targets=TARGETS):
    frame = make_frame(observations(code), region)
    models, metrics = {}, {}
    for target in targets:
        models[target], metrics[target] = train_target(frame, region, target)

    path = model_path(code)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        joblib.dump({"region": region.model_dump(), "models": models, "metrics": metrics}, temporary_path)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return metrics


def read_model(code: str, region: Region):
    path = model_path(code)
    if not path.is_file():
        raise FileNotFoundError(f"Train a model for {code} first")
    bundle = joblib.load(path)
    if bundle["region"] != region.model_dump():
        raise ValueError(f"Configuration for {code} changed; retrain its model")
    return bundle


def forecast(code: str, region: Region, start: datetime | None, periods: int):
    bundle = read_model(code, region)
    step = timedelta(minutes=region.interval_minutes)
    if not 1 <= periods <= timedelta(days=1) // step:
        raise ValueError("periods must fit within a 24-hour forecast horizon")
    last = latest_actual(code)
    if last is None:
        raise ValueError(f"No actual observations for {code}")
    first = utc_slot(start, region) if start is not None else last + step
    if first <= last:
        raise ValueError("start must follow the most recent actual observation")
    if first - last > timedelta(days=1):
        raise ValueError("start is more than 24 hours past the most recent actual observation")
    end = first + (periods - 1) * step
    times = pd.date_range(first, periods=periods, freq=pd.Timedelta(step), tz="UTC")
    frame = make_frame(observations(code, first - timedelta(days=7), end), region)
    local_times = times.tz_convert(ZoneInfo(region.timezone))
    rows = [{"datetime": value.isoformat()} for value in local_times]
    for target, model in bundle["models"].items():
        features = feature_matrix(frame, times, region, target)
        predicted = predict_target(model, features, target)
        for row, value in zip(rows, predicted):
            row[target] = round(float(value), 4)

    missing = [name for name in region.factors if frame[name].reindex(times).isna().any()]
    return {
        "region": code,
        "timezone": region.timezone,
        "interval_minutes": region.interval_minutes,
        "price_unit": f"{region.currency}/MWh",
        "missing_factors": missing,
        "predictions": rows,
    }
