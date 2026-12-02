"""
ETL Шаг 2: Загрузка сырых данных из файлов в PostgreSQL.
- Создает таблицы raw_air_quality, raw_industry, etl_log.
- Загружает данные из data/raw/*.csv.
- Обеспечивает идемпотентность (ON CONFLICT DO UPDATE).
- Пишет логи в таблицу etl_log.
"""
import logging
import sys
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from config import DB_URL, AIR_RAW_FILE, INDUSTRY_RAW_FILE

# --- Настройка логирования ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def get_engine():
    return create_engine(DB_URL)


def init_db(engine):
    """Создает таблицы, если их нет."""
    logger.info("Инициализация структуры БД...")
    with engine.begin() as conn:
        # 1. Журнал загрузок (требование методички)
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS etl_log (
                id SERIAL PRIMARY KEY,
                load_time TIMESTAMP DEFAULT NOW(),
                source_name VARCHAR(100),
                records_count INT,
                status VARCHAR(50),
                error_message TEXT
            )
        """))

        # 2. Сырые данные по воздуху
        # Составной первичный ключ (datetime, city) для корректной работы с 12 городами
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS raw_air_quality (
                datetime TIMESTAMP NOT NULL,
                city VARCHAR(100) NOT NULL,
                lat FLOAT,
                lon FLOAT,
                pm2_5 FLOAT,
                source VARCHAR(50),
                loaded_at TIMESTAMP DEFAULT NOW(),
                PRIMARY KEY (datetime, city)
            )
        """))

        # 3. Сырые данные по промышленности
        # Используем id как первичный ключ, остальные поля могут обновляться
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS raw_industry (
                id INT PRIMARY KEY,
                city VARCHAR(100),
                region VARCHAR(100),
                industry_type VARCHAR(100),
                capacity_tons_year INT,
                co2_factor FLOAT,
                pm_emission_factor FLOAT,
                employees INT,
                valid_from DATE,
                valid_to DATE,
                is_current BOOLEAN,
                loaded_at TIMESTAMP DEFAULT NOW()
            )
        """))
    logger.info("Структура БД готова.")


def log_to_db(engine, source_name, records_count, status, error_message=None):
    """Запись в журнал загрузок."""
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO etl_log (source_name, records_count, status, error_message)
                VALUES (:source, :count, :status, :error)
            """), {
                "source": source_name,
                "count": records_count,
                "status": status,
                "error": error_message
            })
    except Exception as e:
        logger.error(f"Не удалось записать лог в БД: {e}")


def load_air_quality_to_db(engine):
    """Загрузка данных по воздуху из CSV в raw_air_quality."""
    if not AIR_RAW_FILE.exists():
        logger.error(f"Файл {AIR_RAW_FILE} не найден.")
        return 0

    logger.info("Чтение данных по воздуху из CSV...")
    df = pd.read_csv(AIR_RAW_FILE)
    
    # Приводим типы
    df["datetime"] = pd.to_datetime(df["datetime"])
    df["pm2_5"] = df["pm2_5"].astype(float)

    rows = df.to_dict("records")
    loaded_count = 0

    try:
        with engine.begin() as conn:
            # Используем UPSERT: если запись с таким (datetime, city) есть, обновляем pm2_5
            stmt = text("""
                INSERT INTO raw_air_quality (datetime, city, lat, lon, pm2_5, source)
                VALUES (:datetime, :city, :lat, :lon, :pm2_5, :source)
                ON CONFLICT (datetime, city) DO UPDATE SET
                    pm2_5 = EXCLUDED.pm2_5,
                    loaded_at = NOW()
            """)
            
            for row in rows:
                conn.execute(stmt, row)
                loaded_count += 1

        logger.info(f"Загружено/обновлено {loaded_count} записей в raw_air_quality.")
        return loaded_count
    except SQLAlchemyError as e:
        logger.error(f"Ошибка загрузки данных по воздуху: {e}")
        log_to_db(engine, "raw_air_quality", 0, "ERROR", str(e))
        return 0


def load_industry_to_db(engine):
    """Загрузка справочника промышленности из CSV в raw_industry."""
    if not INDUSTRY_RAW_FILE.exists():
        logger.error(f"Файл {INDUSTRY_RAW_FILE} не найден.")
        return 0

    logger.info("Чтение справочника промышленности из CSV...")
    df = pd.read_csv(INDUSTRY_RAW_FILE)
    
    # Заполняем пропуски (valid_to может быть пустым)
    df["valid_to"] = df["valid_to"].fillna(pd.NaT)

    rows = df.to_dict("records")
    loaded_count = 0

    try:
        with engine.begin() as conn:
            stmt = text("""
                INSERT INTO raw_industry (
                    id, city, region, industry_type, capacity_tons_year, 
                    co2_factor, pm_emission_factor, employees, valid_from, valid_to, is_current
                )
                VALUES (
                    :id, :city, :region, :industry_type, :capacity_tons_year,
                    :co2_factor, :pm_emission_factor, :employees, :valid_from, :valid_to, :is_current
                )
                ON CONFLICT (id) DO UPDATE SET
                    city = EXCLUDED.city,
                    region = EXCLUDED.region,
                    industry_type = EXCLUDED.industry_type,
                    capacity_tons_year = EXCLUDED.capacity_tons_year,
                    co2_factor = EXCLUDED.co2_factor,
                    pm_emission_factor = EXCLUDED.pm_emission_factor,
                    employees = EXCLUDED.employees,
                    is_current = EXCLUDED.is_current,
                    loaded_at = NOW()
            """)
            
            for row in rows:
                # Обработка NaT для передачи в БД
                if pd.isna(row["valid_to"]):
                    row["valid_to"] = None
                    
                conn.execute(stmt, row)
                loaded_count += 1

        logger.info(f"Загружено/обновлено {loaded_count} записей в raw_industry.")
        return loaded_count
    except SQLAlchemyError as e:
        logger.error(f"Ошибка загрузки справочника: {e}")
        log_to_db(engine, "raw_industry", 0, "ERROR", str(e))
        return 0


def main():
    logger.info("=== СТАРТ ETL: ЗАГРУЗКА В POSTGRESQL ===")
    engine = get_engine()
    
    try:
        init_db(engine)
        
        # Загрузка воздуха
        air_count = load_air_quality_to_db(engine)
        log_to_db(engine, "raw_air_quality", air_count, "SUCCESS")
        
        # Загрузка справочника
        ind_count = load_industry_to_db(engine)
        log_to_db(engine, "raw_industry", ind_count, "SUCCESS")
        
        logger.info("=== ЗАГРУЗКА В БД ЗАВЕРШЕНА УСПЕШНО ===")
    except Exception as e:
        logger.error(f"Критическая ошибка при работе ETL: {e}")
        log_to_db(engine, "pipeline", 0, "CRITICAL_ERROR", str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()