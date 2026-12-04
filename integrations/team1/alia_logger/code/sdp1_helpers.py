# Extracted unchanged functions/model definitions; excludes original top-level run.
import pandas as pd
import numpy as np
from pathlib import Path
import matplotlib.pyplot as plt
LAGS = [1, 2, 3, 6, 12, 24, 36, 48, 72, 168]
ROLL_WINDOWS = [3, 6, 12, 24, 48, 168]
STD_WINDOWS = [6, 24, 48, 168]

def build_features(ts: pd.DataFrame) -> pd.DataFrame:
    x = ts.copy()
    y = x['energy_kwh']
    for lag in LAGS:
        x[f'lag_{lag}'] = y.shift(lag)
    for win in ROLL_WINDOWS:
        x[f'roll_mean_{win}'] = y.shift(1).rolling(win).mean()
        x[f'roll_min_{win}'] = y.shift(1).rolling(win).min()
        x[f'roll_max_{win}'] = y.shift(1).rolling(win).max()
    for win in STD_WINDOWS:
        x[f'roll_std_{win}'] = y.shift(1).rolling(win).std()
    x['diff_1'] = y.shift(1) - y.shift(2)
    x['diff_24'] = y.shift(1) - y.shift(24)
    idx = x.index
    x['hour'] = idx.hour
    x['dayofweek'] = idx.dayofweek
    x['month'] = idx.month
    x['dayofyear'] = idx.dayofyear
    x['is_weekend'] = (idx.dayofweek >= 5).astype(int)
    x['hour_sin'] = np.sin(2 * np.pi * x['hour'] / 24)
    x['hour_cos'] = np.cos(2 * np.pi * x['hour'] / 24)
    x['dow_sin'] = np.sin(2 * np.pi * x['dayofweek'] / 7)
    x['dow_cos'] = np.cos(2 * np.pi * x['dayofweek'] / 7)
    x['doy_sin'] = np.sin(2 * np.pi * x['dayofyear'] / 365)
    x['doy_cos'] = np.cos(2 * np.pi * x['dayofyear'] / 365)
    return x.dropna()

def build_future_row(series: pd.Series, next_timestamp: pd.Timestamp, feature_cols: list[str]) -> pd.DataFrame:
    row = {}
    for lag in LAGS:
        row[f'lag_{lag}'] = float(series.iloc[-lag])
    for win in ROLL_WINDOWS:
        hist = series.iloc[-win:]
        row[f'roll_mean_{win}'] = float(hist.mean())
        row[f'roll_min_{win}'] = float(hist.min())
        row[f'roll_max_{win}'] = float(hist.max())
    for win in STD_WINDOWS:
        hist = series.iloc[-win:]
        row[f'roll_std_{win}'] = float(hist.std())
    row['diff_1'] = float(series.iloc[-1] - series.iloc[-2])
    row['diff_24'] = float(series.iloc[-1] - series.iloc[-24])
    row['was_missing'] = 0
    row['hour'] = next_timestamp.hour
    row['dayofweek'] = next_timestamp.dayofweek
    row['month'] = next_timestamp.month
    row['dayofyear'] = next_timestamp.dayofyear
    row['is_weekend'] = int(next_timestamp.dayofweek >= 5)
    row['hour_sin'] = np.sin(2 * np.pi * row['hour'] / 24)
    row['hour_cos'] = np.cos(2 * np.pi * row['hour'] / 24)
    row['dow_sin'] = np.sin(2 * np.pi * row['dayofweek'] / 7)
    row['dow_cos'] = np.cos(2 * np.pi * row['dayofweek'] / 7)
    row['doy_sin'] = np.sin(2 * np.pi * row['dayofyear'] / 365)
    row['doy_cos'] = np.cos(2 * np.pi * row['dayofyear'] / 365)
    return pd.DataFrame([row])[feature_cols]

def mae(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return float(np.mean(np.abs(y_true - y_pred)))

def rmse(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor, ExtraTreesRegressor, HistGradientBoostingRegressor
models = {'Ridge_a1': Pipeline([('imputer', SimpleImputer(strategy='median')), ('scaler', StandardScaler()), ('model', Ridge(alpha=1.0))]), 'Ridge_a10': Pipeline([('imputer', SimpleImputer(strategy='median')), ('scaler', StandardScaler()), ('model', Ridge(alpha=10.0))]), 'Ridge_a50': Pipeline([('imputer', SimpleImputer(strategy='median')), ('scaler', StandardScaler()), ('model', Ridge(alpha=50.0))]), 'RF_300_d12': Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', RandomForestRegressor(n_estimators=300, max_depth=12, min_samples_leaf=2, random_state=42, n_jobs=-1))]), 'RF_500_d16': Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', RandomForestRegressor(n_estimators=500, max_depth=16, min_samples_leaf=2, random_state=42, n_jobs=-1))]), 'ET_400_d14': Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', ExtraTreesRegressor(n_estimators=400, max_depth=14, min_samples_leaf=2, random_state=42, n_jobs=-1))]), 'ET_600_none': Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', ExtraTreesRegressor(n_estimators=600, max_depth=None, min_samples_leaf=2, random_state=42, n_jobs=-1))]), 'HGB_lr005_d6': Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', HistGradientBoostingRegressor(learning_rate=0.05, max_depth=6, max_iter=500, random_state=42))]), 'HGB_lr003_d8': Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', HistGradientBoostingRegressor(learning_rate=0.03, max_depth=8, max_iter=700, random_state=42))])}
xgb_available = False
try:
    from xgboost import XGBRegressor
    xgb_available = True
    models['XGB_400_d6'] = Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', XGBRegressor(n_estimators=400, max_depth=6, learning_rate=0.05, subsample=0.9, colsample_bytree=0.9, reg_alpha=0.0, reg_lambda=1.0, objective='reg:squarederror', random_state=42, n_jobs=-1))])
    models['XGB_700_d5'] = Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', XGBRegressor(n_estimators=700, max_depth=5, learning_rate=0.03, subsample=0.9, colsample_bytree=0.85, reg_alpha=0.0, reg_lambda=1.5, objective='reg:squarederror', random_state=42, n_jobs=-1))])
    models['XGB_900_d4'] = Pipeline([('imputer', SimpleImputer(strategy='median')), ('model', XGBRegressor(n_estimators=900, max_depth=4, learning_rate=0.025, subsample=0.95, colsample_bytree=0.85, reg_alpha=0.0, reg_lambda=2.0, objective='reg:squarederror', random_state=42, n_jobs=-1))])
except Exception:
    pass
