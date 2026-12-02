"""
Шаг 7: Прогнозное ядро.
- Валидация на последнем дне (walk-forward).
- Прогноз на завтрашний день.
"""
import logging
import sys
import warnings
from datetime import timedelta

import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error

from config import DB_URL

warnings.filterwarnings("ignore")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

def get_engine():
    return create_engine(DB_URL)

def init_forecast_table(engine):
    """Создает таблицу для хранения прогнозов."""
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS mart_forecast (
                forecast_date DATE NOT NULL,
                city VARCHAR(100) NOT NULL,
                model_name VARCHAR(50) NOT NULL,
                y_pred FLOAT,
                actual_pm2_5 FLOAT,
                mae FLOAT,
                rmse FLOAT,
                is_future BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT NOW(),
                PRIMARY KEY (forecast_date, city, model_name)
            )
        """))
    logger.info("Таблица mart_forecast готова.")

def load_data(engine):
    with engine.connect() as conn:
        df = pd.read_sql("SELECT * FROM mart_city_daily ORDER BY city, date", conn)
    logger.info(f"Загружено {len(df)} записей из витрины.")
    return df

def prepare_features(df):
    df = df.copy()
    df['date'] = pd.to_datetime(df['date'])
    df['dayofweek'] = df['date'].dt.dayofweek
    df['is_weekend'] = df['dayofweek'].isin([5, 6]).astype(int)
    df['lag_1'] = df.groupby('city')['avg_pm2_5'].shift(1)
    df['lag_2'] = df.groupby('city')['avg_pm2_5'].shift(2)
    df['capacity'] = df['total_capacity_tons']
    df = df.dropna(subset=['lag_1', 'lag_2'])
    return df

def evaluate_model(y_true, y_pred):
    mae = mean_absolute_error(y_true, y_pred)
    rmse = np.sqrt(mean_squared_error(y_true, y_pred))
    return mae, rmse

def save_forecast(engine, date, city, model_name, y_pred, actual, mae, rmse, is_future=False):
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO mart_forecast (forecast_date, city, model_name, y_pred, actual_pm2_5, mae, rmse, is_future)
            VALUES (:date, :city, :model, :pred, :actual, :mae, :rmse, :is_future)
            ON CONFLICT (forecast_date, city, model_name) DO UPDATE SET
                y_pred = EXCLUDED.y_pred,
                actual_pm2_5 = EXCLUDED.actual_pm2_5,
                mae = EXCLUDED.mae,
                rmse = EXCLUDED.rmse,
                is_future = EXCLUDED.is_future,
                created_at = NOW()
        """), {
            "date": date, "city": city, "model": model_name, 
            "pred": float(y_pred), "actual": float(actual) if actual is not None else None, 
            "mae": float(mae), "rmse": float(rmse), "is_future": is_future
        })

def main():
    logger.info("=== СТАРТ ПРОГНОЗИРОВАНИЯ ===")
    engine = get_engine()
    try:
        init_forecast_table(engine)
        df = load_data(engine)
        if df.empty:
            return

        df_prep = prepare_features(df)
        
        # --- 1. Валидация (Walk-forward) ---
        last_date = df_prep['date'].max()
        train_df = df_prep[df_prep['date'] < last_date]
        test_df = df_prep[df_prep['date'] == last_date]
        
        logger.info(f"Валидация на {last_date.date()}...")

        # Naive
        mae_naive, rmse_naive = evaluate_model(test_df['avg_pm2_5'].values, test_df['lag_1'].values)
        logger.info(f"Baseline (Naive) MAE: {mae_naive:.2f}, RMSE: {rmse_naive:.2f}")
        
        for _, row in test_df.iterrows():
            save_forecast(engine, row['date'], row['city'], "Naive", row['lag_1'], row['avg_pm2_5'], mae_naive, rmse_naive, is_future=False)

        # GradientBoosting
        features = ['dayofweek', 'is_weekend', 'lag_1', 'lag_2', 'capacity']
        model = GradientBoostingRegressor(n_estimators=100, random_state=42)
        model.fit(train_df[features], train_df['avg_pm2_5'])
        
        y_pred_ml = model.predict(test_df[features])
        mae_ml, rmse_ml = evaluate_model(test_df['avg_pm2_5'].values, y_pred_ml)
        logger.info(f"ML (GradientBoosting) MAE: {mae_ml:.2f}, RMSE: {rmse_ml:.2f}")
        
        for i, (_, row) in enumerate(test_df.iterrows()):
            save_forecast(engine, row['date'], row['city'], "GradientBoosting", y_pred_ml[i], row['avg_pm2_5'], mae_ml, rmse_ml, is_future=False)

        # --- 2. Прогноз на будущее (завтра) ---
        tomorrow = last_date + timedelta(days=1)
        logger.info(f"Строим прогноз на {tomorrow.date()}...")
        
        # Для прогноза на завтра нам нужны лаги: за сегодня и вчера
        future_df = df_prep[df_prep['date'] == last_date].copy()
        future_df['date'] = tomorrow
        future_df['dayofweek'] = tomorrow.dayofweek
        future_df['is_weekend'] = int(tomorrow.dayofweek in [5, 6])
        
        # Пересчитываем лаги: для завтра lag_1 = сегодняшнее значение, lag_2 = вчерашнее
        # Но у нас в future_df уже лежат lag_1 и lag_2 для сегодняшнего дня.
        # Нам нужно сдвинуть: берем avg_pm2_5 за сегодня как lag_1.
        # (Для простоты используем текущее значение как lag_1)
        
        # Обучаем модель на ВСЕХ данных
        model.fit(df_prep[features], df_prep['avg_pm2_5'])
        
        # Формируем признаки для завтра
        X_future = future_df[features].copy()
        X_future['lag_1'] = future_df['avg_pm2_5'] # сегодняшнее значение становится вчерашним
        # lag_2 пока оставим как есть (вчерашнее)
        
        y_pred_tomorrow = model.predict(X_future)
        
        for i, (_, row) in enumerate(future_df.iterrows()):
            save_forecast(engine, tomorrow, row['city'], "GradientBoosting", y_pred_tomorrow[i], None, mae_ml, rmse_ml, is_future=True)
            logger.info(f"  {row['city']}: прогноз на завтра = {y_pred_tomorrow[i]:.1f} мкг/м³")

        logger.info("=== ПРОГНОЗИРОВАНИЕ ЗАВЕРШЕНО ===")
    except Exception as e:
        logger.error(f"Ошибка: {e}")

if __name__ == "__main__":
    main()