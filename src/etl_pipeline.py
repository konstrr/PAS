"""
ETL Шаг 1: Извлечение данных из API и справочника.
- Тянет данные по воздуху для всех городов из config/cities.csv.
- Инкрементально сохраняет в data/raw/air_quality.csv.
- Копирует справочник в data/raw/industry_loaded.csv.
- Устойчив к сбоям (retry).
"""
import logging
import os
import sys
from datetime import datetime, timedelta

import pandas as pd
import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config import (
    CITIES_FILE,
    INDUSTRY_REFERENCE_FILE,
    AIR_RAW_FILE,
    INDUSTRY_RAW_FILE,
    ETL_LOG_FILE,
    OPEN_METEO_URL,
    API_TIMEOUT,
    API_RETRIES,
    API_BACKOFF,
    API_PAST_DAYS,
)

# --- Настройка логирования ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(ETL_LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


@retry(
    stop=stop_after_attempt(API_RETRIES),
    wait=wait_exponential(multiplier=API_BACKOFF, min=2, max=10),
    retry=retry_if_exception_type((requests.RequestException, ValueError)),
    reraise=True,
)
def fetch_city_air_quality(city: str, lat: float, lon: float) -> list[dict]:
    """Запрос к Open-Meteo для одного города с retry."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "pm2_5",
        "past_days": API_PAST_DAYS,
        "timezone": "auto",
    }
    logger.info(f"Запрос API для города: {city} ({lat}, {lon})")
    
    response = requests.get(OPEN_METEO_URL, params=params, timeout=API_TIMEOUT)
    response.raise_for_status()
    data = response.json()

    hourly = data.get("hourly", {})
    times = hourly.get("time", [])
    pm25_values = hourly.get("pm2_5", [])

    records = []
    for t, pm in zip(times, pm25_values):
        if pm is not None:  # API иногда отдаёт null
            records.append({
                "datetime": t,
                "city": city,
                "lat": lat,
                "lon": lon,
                "pm2_5": pm,
                "source": "open_meteo_api",
            })
    return records


def load_cities() -> pd.DataFrame:
    """Читает конфиг с городами."""
    if not CITIES_FILE.exists():
        logger.error(f"Файл с городами не найден: {CITIES_FILE}")
        sys.exit(1)
    df = pd.read_csv(CITIES_FILE)
    logger.info(f"Загружено {len(df)} городов из конфига.")
    return df


def save_incremental_air(new_data: list[dict]) -> int:
    """Сохраняет данные по воздуху с дедупликацией по (datetime, city)."""
    if not new_data:
        logger.warning("Нет новых данных по воздуху для сохранения.")
        return 0

    new_df = pd.DataFrame(new_data)

    if AIR_RAW_FILE.exists():
        old_df = pd.read_csv(AIR_RAW_FILE)
        combined_df = pd.concat([old_df, new_df], ignore_index=True)
        combined_df = combined_df.drop_duplicates(subset=["datetime", "city"], keep="last")
        added = len(combined_df) - len(old_df)
    else:
        combined_df = new_df
        added = len(new_df)

    combined_df.to_csv(AIR_RAW_FILE, index=False, encoding="utf-8")
    logger.info(f"Данные по воздуху сохранены. Всего записей: {len(combined_df)}, добавлено новых: {added}.")
    return added


def copy_industry_reference() -> None:
    """Копирует сгенерированный справочник в папку raw."""
    if not INDUSTRY_REFERENCE_FILE.exists():
        logger.error(f"Справочник не найден: {INDUSTRY_REFERENCE_FILE}. Запустите generate_industry_reference.py")
        return
    
    df = pd.read_csv(INDUSTRY_REFERENCE_FILE)
    df.to_csv(INDUSTRY_RAW_FILE, index=False, encoding="utf-8")
    logger.info(f"Справочник промышленности скопирован в raw ({len(df)} записей).")


def main():
    logger.info("=== СТАРТ ETL: ЗАГРУЗКА ДАННЫХ ===")
    
    cities_df = load_cities()
    all_air_records = []
    
    for _, row in cities_df.iterrows():
        try:
            records = fetch_city_air_quality(row["city"], row["lat"], row["lon"])
            all_air_records.extend(records)
        except Exception as e:
            logger.error(f"Не удалось получить данные для города {row['city']} после {API_RETRIES} попыток: {e}")

    save_incremental_air(all_air_records)
    copy_industry_reference()
    
    logger.info("=== ETL ЗАВЕРШЕН УСПЕШНО ===")


if __name__ == "__main__":
    main()