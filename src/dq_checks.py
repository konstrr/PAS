"""
Шаг 5: Проверки качества данных (DQ).
Реализует 7 обязательных проверок для профиля УД.
Сохраняет результаты в таблицу dq_results.
"""
import logging
import sys
from datetime import datetime, timedelta
import pandas as pd
from sqlalchemy import create_engine, text

from config import DB_URL

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

def get_engine():
    return create_engine(DB_URL)

def init_dq_table(engine):
    """Создает таблицу для хранения результатов проверок."""
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS dq_results (
                check_id SERIAL PRIMARY KEY,
                check_name VARCHAR(100),
                table_name VARCHAR(100),
                check_type VARCHAR(50),
                passed BOOLEAN,
                failed_count INT,
                total_count INT,
                error_details TEXT,
                run_at TIMESTAMP DEFAULT NOW()
            )
        """))
    logger.info("Таблица dq_results готова.")

def run_check(engine, check_name, table_name, check_type, query_failed, query_total):
    """Выполняет одну проверку и сохраняет результат."""
    with engine.begin() as conn:
        # Считаем общее количество
        total = conn.execute(text(query_total)).scalar() or 0
        # Считаем количество ошибок
        failed = conn.execute(text(query_failed)).scalar() or 0
        
        passed = (failed == 0)
        
        conn.execute(text("""
            INSERT INTO dq_results (check_name, table_name, check_type, passed, failed_count, total_count, error_details)
            VALUES (:name, :table, :type, :passed, :failed, :total, :details)
        """), {
            "name": check_name,
            "table": table_name,
            "type": check_type,
            "passed": passed,
            "failed": failed,
            "total": total,
            "details": "OK" if passed else f"Найдено {failed} ошибок"
        })
        
    status = "✅ PASSED" if passed else "❌ FAILED"
    logger.info(f"[{status}] {check_name} ({table_name}) - Ошибок: {failed} из {total}")

def run_all_checks(engine):
    logger.info("=== ЗАПУСК ПРОВЕРОК КАЧЕСТВА ДАННЫХ (DQ) ===")
    
    # --- 1. Полнота (Completeness) ---
    # В stg_air_quality не должно быть пустых pm2_5
    run_check(
        engine, 
        "Полнота данных: отсутствие пустых pm2_5", 
        "stg_air_quality", 
        "Completeness",
        "SELECT COUNT(*) FROM stg_air_quality WHERE pm2_5 IS NULL",
        "SELECT COUNT(*) FROM stg_air_quality"
    )
    
    # --- 2. Уникальность (Uniqueness) ---
    # В mart_city_daily не должно быть дублей по (date, city)
    run_check(
        engine,
        "Уникальность: дубликаты в витрине",
        "mart_city_daily",
        "Uniqueness",
        """SELECT COUNT(*) FROM (
            SELECT date, city, COUNT(*) 
            FROM mart_city_daily 
            GROUP BY date, city 
            HAVING COUNT(*) > 1
        ) as dups""",
        "SELECT COUNT(*) FROM mart_city_daily"
    )

    # --- 3. Допустимость значений (Validity) ---
    # pm2_5 не может быть отрицательным
    run_check(
        engine,
        "Допустимость: pm2_5 >= 0",
        "stg_air_quality",
        "Validity",
        "SELECT COUNT(*) FROM stg_air_quality WHERE pm2_5 < 0",
        "SELECT COUNT(*) FROM stg_air_quality"
    )

    # --- 4. Соответствие диапазонам (Range) ---
    # pm2_5 в разумных пределах (0 - 1000 мкг/м3)
    run_check(
        engine,
        "Диапазон: pm2_5 от 0 до 1000",
        "stg_air_quality",
        "Range",
        "SELECT COUNT(*) FROM stg_air_quality WHERE pm2_5 > 1000",
        "SELECT COUNT(*) FROM stg_air_quality"
    )

    # --- 5. Ссылочная целостность (Referential Integrity) ---
    # Все города в витрине должны быть в dim_city
    run_check(
        engine,
        "Ссылочная целостность: города в витрине есть в справочнике",
        "mart_city_daily",
        "Referential Integrity",
        """SELECT COUNT(*) FROM mart_city_daily m 
           LEFT JOIN dim_city d ON m.city = d.city 
           WHERE d.city IS NULL""",
        "SELECT COUNT(*) FROM mart_city_daily"
    )

    # --- 6. Соответствие типов (Type) ---
    # Проверка, что измерений за день больше 0 (значит, данные распарсились корректно)
    run_check(
        engine,
        "Типы: количество измерений > 0",
        "mart_city_daily",
        "Type",
        "SELECT COUNT(*) FROM mart_city_daily WHERE measurement_count <= 0",
        "SELECT COUNT(*) FROM mart_city_daily"
    )

    # --- 7. Актуальность (Freshness) ---
    # Данные не должны быть старше 3 дней от текущей даты
    # (Используем CURRENT_DATE - INTERVAL '3 days')
    run_check(
        engine,
        "Актуальность: данные не старше 3 дней",
        "stg_air_quality",
        "Freshness",
        "SELECT COUNT(*) FROM stg_air_quality WHERE datetime < (CURRENT_DATE - INTERVAL '3 days')",
        "SELECT COUNT(*) FROM stg_air_quality"
    )
    
    logger.info("=== ПРОВЕРКИ DQ ЗАВЕРШЕНЫ ===")

def main():
    engine = get_engine()
    try:
        init_dq_table(engine)
        run_all_checks(engine)
    except Exception as e:
        logger.error(f"Ошибка при выполнении DQ проверок: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()