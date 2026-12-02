"""
Шаг 4: Трансформация данных (Raw -> Staging -> DIM -> MART).
- Очищает данные (stg).
- Создает справочники (dim_city).
- Строит суточную витрину с объединением воздуха и промышленности (mart_city_daily).
"""
import logging
import sys

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from config import DB_URL

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def get_engine():
    return create_engine(DB_URL)


def init_layers(engine):
    """Создает таблицы для Staging, DIM и MART."""
    logger.info("Создание таблиц слоев STG, DIM, MART...")
    with engine.begin() as conn:
        # 1. STAGING (Очищенные сырые данные)
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS stg_air_quality (
                datetime TIMESTAMP NOT NULL,
                city VARCHAR(100) NOT NULL,
                pm2_5 FLOAT,
                lat FLOAT,
                lon FLOAT,
                is_valid BOOLEAN,
                PRIMARY KEY (datetime, city)
            )
        """))
        
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS stg_industry (
                id INT PRIMARY KEY,
                city VARCHAR(100),
                industry_type VARCHAR(100),
                capacity_tons_year INT,
                pm_emission_factor FLOAT,
                is_valid BOOLEAN
            )
        """))

        # 2. DIMENSIONS (Справочники)
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS dim_city (
                city_id SERIAL PRIMARY KEY,
                city VARCHAR(100) UNIQUE NOT NULL,
                region VARCHAR(100),
                lat FLOAT,
                lon FLOAT
            )
        """))

        # 3. DATA MART (Витрина для аналитики)
        # Агрегируем по дням и объединяем с мощностями промышленности
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS mart_city_daily (
                date DATE NOT NULL,
                city VARCHAR(100) NOT NULL,
                avg_pm2_5 FLOAT,
                max_pm2_5 FLOAT,
                min_pm2_5 FLOAT,
                measurement_count INT,
                total_capacity_tons FLOAT,
                total_pm_factor FLOAT,
                PRIMARY KEY (date, city)
            )
        """))
    logger.info("Таблицы слоев созданы.")


def process_staging(engine):
    """Перенос Raw -> Staging с проверками качества (DQ)."""
    logger.info("Трансформация Raw -> Staging...")
    with engine.begin() as conn:
        # 1. Очистка воздуха
        conn.execute(text("""
            TRUNCATE TABLE stg_air_quality;
            
            INSERT INTO stg_air_quality (datetime, city, pm2_5, lat, lon, is_valid)
            SELECT 
                datetime,
                city,
                pm2_5,
                lat,
                lon,
                -- Проверка допустимости (pm2_5 >= 0)
                CASE WHEN pm2_5 >= 0 THEN TRUE ELSE FALSE END as is_valid
            FROM raw_air_quality
        """))

        # 2. Очистка промышленности
        conn.execute(text("""
            TRUNCATE TABLE stg_industry;
            
            INSERT INTO stg_industry (id, city, industry_type, capacity_tons_year, pm_emission_factor, is_valid)
            SELECT 
                id,
                city,
                industry_type,
                capacity_tons_year,
                pm_emission_factor,
                -- Проверка: мощность > 0 и коэфф. выброса > 0
                CASE WHEN capacity_tons_year > 0 AND pm_emission_factor > 0 THEN TRUE ELSE FALSE END as is_valid
            FROM raw_industry
        """))
    logger.info("Staging заполнен.")


def populate_dim_city(engine):
    """Заполнение справочника городов из сырых данных."""
    logger.info("Обновление dim_city...")
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO dim_city (city, region, lat, lon)
            SELECT DISTINCT 
                city, 
                -- Берем регион из промышленности, так как там он есть
                (SELECT region FROM raw_industry i WHERE i.city = a.city LIMIT 1) as region,
                lat, 
                lon
            FROM raw_air_quality a
            ON CONFLICT (city) DO NOTHING
        """))
    logger.info("dim_city обновлен.")


def build_mart(engine):
    """Построение витрины mart_city_daily."""
    logger.info("Построение витрины mart_city_daily...")
    with engine.begin() as conn:
        # Очищаем витрину перед полной перезагрузкой
        conn.execute(text("TRUNCATE TABLE mart_city_daily;"))
        
        # Сложный запрос: агрегируем воздух по дням и джоиним с суммой мощностей по городу
        conn.execute(text("""
            INSERT INTO mart_city_daily (
                date, city, avg_pm2_5, max_pm2_5, min_pm2_5, measurement_count, 
                total_capacity_tons, total_pm_factor
            )
            SELECT 
                stg.datetime::DATE as date,
                stg.city,
                AVG(stg.pm2_5) as avg_pm2_5,
                MAX(stg.pm2_5) as max_pm2_5,
                MIN(stg.pm2_5) as min_pm2_5,
                COUNT(*) as measurement_count,
                COALESCE(SUM(ind.capacity_tons_year), 0) as total_capacity_tons,
                COALESCE(SUM(ind.pm_emission_factor), 0) as total_pm_factor
            FROM stg_air_quality stg
            LEFT JOIN stg_industry ind ON stg.city = ind.city AND ind.is_valid = TRUE
            WHERE stg.is_valid = TRUE
            GROUP BY stg.datetime::DATE, stg.city
            ORDER BY date, city
        """))
    logger.info("Витрина mart_city_daily построена.")


def main():
    logger.info("=== СТАРТ ТРАНСФОРМАЦИИ ДАННЫХ ===")
    engine = get_engine()
    
    try:
        init_layers(engine)
        process_staging(engine)
        populate_dim_city(engine)
        build_mart(engine)
        logger.info("=== ТРАНСФОРМАЦИЯ УСПЕШНО ЗАВЕРШЕНА ===")
    except SQLAlchemyError as e:
        logger.error(f"Ошибка при трансформации: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()