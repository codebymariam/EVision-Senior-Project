import pandas as pd
import numpy as np
from pathlib import Path
import matplotlib.pyplot as plt

# =========================
# 1) INPUT / OUTPUT
# =========================
INPUT_CSV = 'ACN_Hourly_Demand.csv'
OUTPUT_FOLDER = 'ev_next_hour_improved_output'
Path(OUTPUT_FOLDER).mkdir(parents=True, exist_ok=True)

# =========================
# 2) LOAD DATA
# =========================
df = pd.read_csv(INPUT_CSV)
df['timestamp_hour'] = pd.to_datetime(df['timestamp_hour'])
df = df.sort_values('timestamp_hour').reset_index(drop=True)

if 'energy_kwh' not in df.columns:
    raise ValueError("Column 'energy_kwh' not found.")

# =========================
# 3) CLEAN + CONTINUOUS HOURLY SERIES
# =========================
full_index = pd.date_range(df['timestamp_hour'].min(), df['timestamp_hour'].max(), freq='h')
clean = df.set_index('timestamp_hour')[['energy_kwh']].reindex(full_index)
clean.index.name = 'timestamp_hour'
clean['was_missing'] = clean['energy_kwh'].isna().astype(int)
clean['energy_kwh'] = clean['energy_kwh'].interpolate(method='time')

# =========================
# 4) FEATURE ENGINEERING
# =========================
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


sup = build_features(clean)
feature_cols = [c for c in sup.columns if c != 'energy_kwh']

# =========================
# 5) TIME-SERIES SPLIT
# =========================
TEST_HOURS = 24 * 14
VAL_HOURS = 24 * 14

train = sup.iloc[:-(VAL_HOURS + TEST_HOURS)].copy()
val = sup.iloc[-(VAL_HOURS + TEST_HOURS):-TEST_HOURS].copy()
test = sup.iloc[-TEST_HOURS:].copy()
trainval = pd.concat([train, val], axis=0)

X_train, y_train = train[feature_cols], train['energy_kwh']
X_val, y_val = val[feature_cols], val['energy_kwh']
X_test, y_test = test[feature_cols], test['energy_kwh']
X_trainval, y_trainval = trainval[feature_cols], trainval['energy_kwh']

# =========================
# 6) METRICS
# =========================
def mae(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return float(np.mean(np.abs(y_true - y_pred)))


def rmse(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


results = []

# =========================
# 7) BASELINES
# =========================
results.append({
    'model': 'Naive_Last_Hour',
    'MAE': mae(y_val, val['lag_1'].to_numpy()),
    'RMSE': rmse(y_val, val['lag_1'].to_numpy())
})
results.append({
    'model': 'Seasonal_Naive_24h',
    'MAE': mae(y_val, val['lag_24'].to_numpy()),
    'RMSE': rmse(y_val, val['lag_24'].to_numpy())
})
results.append({
    'model': 'Rolling_Mean_24h',
    'MAE': mae(y_val, val['roll_mean_24'].to_numpy()),
    'RMSE': rmse(y_val, val['roll_mean_24'].to_numpy())
})

# =========================
# 8) ML MODELS
# =========================
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor, ExtraTreesRegressor, HistGradientBoostingRegressor

models = {
    'Ridge_a1': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('scaler', StandardScaler()),
        ('model', Ridge(alpha=1.0))
    ]),
    'Ridge_a10': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('scaler', StandardScaler()),
        ('model', Ridge(alpha=10.0))
    ]),
    'Ridge_a50': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('scaler', StandardScaler()),
        ('model', Ridge(alpha=50.0))
    ]),
    'RF_300_d12': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', RandomForestRegressor(n_estimators=300, max_depth=12, min_samples_leaf=2, random_state=42, n_jobs=-1))
    ]),
    'RF_500_d16': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', RandomForestRegressor(n_estimators=500, max_depth=16, min_samples_leaf=2, random_state=42, n_jobs=-1))
    ]),
    'ET_400_d14': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', ExtraTreesRegressor(n_estimators=400, max_depth=14, min_samples_leaf=2, random_state=42, n_jobs=-1))
    ]),
    'ET_600_none': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', ExtraTreesRegressor(n_estimators=600, max_depth=None, min_samples_leaf=2, random_state=42, n_jobs=-1))
    ]),
    'HGB_lr005_d6': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', HistGradientBoostingRegressor(learning_rate=0.05, max_depth=6, max_iter=500, random_state=42))
    ]),
    'HGB_lr003_d8': Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', HistGradientBoostingRegressor(learning_rate=0.03, max_depth=8, max_iter=700, random_state=42))
    ])
}

xgb_available = False
try:
    from xgboost import XGBRegressor
    xgb_available = True
    models['XGB_400_d6'] = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', XGBRegressor(
            n_estimators=400, max_depth=6, learning_rate=0.05,
            subsample=0.9, colsample_bytree=0.9,
            reg_alpha=0.0, reg_lambda=1.0,
            objective='reg:squarederror', random_state=42, n_jobs=-1
        ))
    ])
    models['XGB_700_d5'] = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', XGBRegressor(
            n_estimators=700, max_depth=5, learning_rate=0.03,
            subsample=0.9, colsample_bytree=0.85,
            reg_alpha=0.0, reg_lambda=1.5,
            objective='reg:squarederror', random_state=42, n_jobs=-1
        ))
    ])
    models['XGB_900_d4'] = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('model', XGBRegressor(
            n_estimators=900, max_depth=4, learning_rate=0.025,
            subsample=0.95, colsample_bytree=0.85,
            reg_alpha=0.0, reg_lambda=2.0,
            objective='reg:squarederror', random_state=42, n_jobs=-1
        ))
    ])
except Exception:
    pass

for name, pipe in models.items():
    pipe.fit(X_train, y_train)
    pred = pipe.predict(X_val)
    results.append({
        'model': name,
        'MAE': mae(y_val, pred),
        'RMSE': rmse(y_val, pred)
    })

validation_results = pd.DataFrame(results).sort_values(['RMSE', 'MAE']).reset_index(drop=True)
best_model_name = validation_results.iloc[0]['model']

# =========================
# 9) RETRAIN BEST MODEL
# =========================
if best_model_name == 'Naive_Last_Hour':
    test_pred = test['lag_1'].to_numpy()
    best_est = None
elif best_model_name == 'Seasonal_Naive_24h':
    test_pred = test['lag_24'].to_numpy()
    best_est = None
elif best_model_name == 'Rolling_Mean_24h':
    test_pred = test['roll_mean_24'].to_numpy()
    best_est = None
else:
    best_est = models[best_model_name]
    best_est.fit(X_trainval, y_trainval)
    test_pred = best_est.predict(X_test)

final_test_metrics = pd.DataFrame([{
    'model': best_model_name,
    'MAE': mae(y_test, test_pred),
    'RMSE': rmse(y_test, test_pred)
}])

# =========================
# 10) NEXT-HOUR FORECAST
# =========================
next_timestamp = clean.index.max() + pd.Timedelta(hours=1)
series = clean['energy_kwh'].copy()
future_row = build_future_row(series, next_timestamp, feature_cols)

if best_model_name == 'Naive_Last_Hour':
    next_hour_pred = float(series.iloc[-1])
elif best_model_name == 'Seasonal_Naive_24h':
    next_hour_pred = float(series.iloc[-24])
elif best_model_name == 'Rolling_Mean_24h':
    next_hour_pred = float(series.iloc[-24:].mean())
else:
    next_hour_pred = float(best_est.predict(future_row)[0])

next_hour_forecast = pd.DataFrame([{
    'forecast_timestamp_hour': next_timestamp,
    'predicted_energy_kwh': next_hour_pred,
    'chosen_model': best_model_name
}])

# =========================
# 11) ONE-WEEK RECURSIVE FORECAST
# =========================
forecast_steps = 24 * 7
future_series = clean['energy_kwh'].copy()
recursive_rows = []

for _ in range(forecast_steps):
    step_timestamp = future_series.index.max() + pd.Timedelta(hours=1)

    if best_model_name == 'Naive_Last_Hour':
        step_pred = float(future_series.iloc[-1])
    elif best_model_name == 'Seasonal_Naive_24h':
        step_pred = float(future_series.iloc[-24])
    elif best_model_name == 'Rolling_Mean_24h':
        step_pred = float(future_series.iloc[-24:].mean())
    else:
        step_row = build_future_row(future_series, step_timestamp, feature_cols)
        step_pred = float(best_est.predict(step_row)[0])

    future_series.loc[step_timestamp] = step_pred
    recursive_rows.append({
        'forecast_timestamp_hour': step_timestamp,
        'predicted_energy_kwh': step_pred,
        'chosen_model': best_model_name
    })

weekly_hourly_forecast = pd.DataFrame(recursive_rows)
weekly_daily_forecast = weekly_hourly_forecast.copy()
weekly_daily_forecast['date'] = weekly_daily_forecast['forecast_timestamp_hour'].dt.date
weekly_daily_forecast = weekly_daily_forecast.groupby('date', as_index=False)['predicted_energy_kwh'].sum()
weekly_daily_forecast = weekly_daily_forecast.rename(columns={'predicted_energy_kwh': 'predicted_daily_energy_kwh'})

# =========================
# 12) FEATURE IMPORTANCE
# =========================
feature_importance_df = None
if best_est is not None:
    model_obj = best_est.named_steps['model']
    if hasattr(model_obj, 'feature_importances_'):
        feature_importance_df = pd.DataFrame({
            'feature': feature_cols,
            'importance': model_obj.feature_importances_
        }).sort_values('importance', ascending=False)
    elif hasattr(model_obj, 'coef_'):
        feature_importance_df = pd.DataFrame({
            'feature': feature_cols,
            'importance': np.abs(model_obj.coef_)
        }).sort_values('importance', ascending=False)

# =========================
# 13) SAVE TABLES
# =========================
clean.reset_index().to_csv(Path(OUTPUT_FOLDER) / 'ACN_Hourly_Demand_Cleaned.csv', index=False)
validation_results.to_csv(Path(OUTPUT_FOLDER) / 'validation_model_comparison_improved.csv', index=False)
final_test_metrics.to_csv(Path(OUTPUT_FOLDER) / 'final_test_metrics_improved.csv', index=False)
next_hour_forecast.to_csv(Path(OUTPUT_FOLDER) / 'next_hour_forecast_improved.csv', index=False)
weekly_hourly_forecast.to_csv(Path(OUTPUT_FOLDER) / 'weekly_hourly_forecast.csv', index=False)
weekly_daily_forecast.to_csv(Path(OUTPUT_FOLDER) / 'weekly_daily_forecast.csv', index=False)

actual_vs_pred = pd.DataFrame({
    'timestamp_hour': test.index,
    'actual_energy_kwh': y_test.to_numpy(),
    'predicted_energy_kwh': test_pred
})
actual_vs_pred.to_csv(Path(OUTPUT_FOLDER) / 'test_actual_vs_predicted_improved.csv', index=False)

if feature_importance_df is not None:
    feature_importance_df.to_csv(Path(OUTPUT_FOLDER) / 'feature_importance_improved.csv', index=False)

# =========================
# 14) PLOTS
# =========================
plot_df = actual_vs_pred.copy()
plot_df['timestamp_hour'] = pd.to_datetime(plot_df['timestamp_hour'])
plot_df['date'] = plot_df['timestamp_hour'].dt.floor('D')

daily_plot_df = plot_df.groupby('date', as_index=False)[['actual_energy_kwh', 'predicted_energy_kwh']].sum()

plt.figure(figsize=(12, 6))
plt.plot(daily_plot_df['date'], daily_plot_df['actual_energy_kwh'], label='Actual')
plt.plot(daily_plot_df['date'], daily_plot_df['predicted_energy_kwh'], label='Predicted')
plt.title('Daily EV Charging Forecasting: Actual vs Predicted')
plt.xlabel('Date')
plt.ylabel('Daily Energy (kWh)')
plt.legend()
plt.xticks(rotation=45)
plt.tight_layout()
plt.savefig(Path(OUTPUT_FOLDER) / 'daily_actual_vs_predicted.png', dpi=200)
plt.close()

plt.figure(figsize=(12, 6))
plt.plot(plot_df['timestamp_hour'], plot_df['actual_energy_kwh'], label='Actual')
plt.plot(plot_df['timestamp_hour'], plot_df['predicted_energy_kwh'], label='Predicted')
plt.title('Hourly EV Charging Forecasting: Actual vs Predicted')
plt.xlabel('Timestamp')
plt.ylabel('Hourly Energy (kWh)')
plt.legend()
plt.xticks(rotation=45)
plt.tight_layout()
plt.savefig(Path(OUTPUT_FOLDER) / 'hourly_actual_vs_predicted.png', dpi=200)
plt.close()

plt.figure(figsize=(12, 6))
plt.plot(weekly_hourly_forecast['forecast_timestamp_hour'], weekly_hourly_forecast['predicted_energy_kwh'])
plt.title('One-Week Hourly EV Charging Forecast')
plt.xlabel('Timestamp')
plt.ylabel('Predicted Energy (kWh)')
plt.xticks(rotation=45)
plt.tight_layout()
plt.savefig(Path(OUTPUT_FOLDER) / 'weekly_hourly_forecast.png', dpi=200)
plt.close()

plt.figure(figsize=(12, 6))
plt.plot(pd.to_datetime(weekly_daily_forecast['date']), weekly_daily_forecast['predicted_daily_energy_kwh'], marker='o')
plt.title('One-Week Daily EV Charging Forecast')
plt.xlabel('Date')
plt.ylabel('Predicted Daily Energy (kWh)')
plt.xticks(rotation=45)
plt.tight_layout()
plt.savefig(Path(OUTPUT_FOLDER) / 'weekly_daily_forecast.png', dpi=200)
plt.close()

# =========================
# 15) PRINT RESULTS
# =========================
print('Validation comparison (improved search):')
print(validation_results.to_string(index=False))
print('')
print('Final test metrics:')
print(final_test_metrics.to_string(index=False))
print('')
print('Next-hour forecast:')
print(next_hour_forecast.to_string(index=False))
print('')
print('Weekly forecast preview:')
print(weekly_hourly_forecast.head(10).to_string(index=False))
if feature_importance_df is not None:
    print('')
    print('Top features:')
    print(feature_importance_df.head(10).to_string(index=False))
print('')
print(f'Files saved in folder: {OUTPUT_FOLDER}')
print(f'XGBoost available: {xgb_available}')
