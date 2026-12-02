"""Центральная конфигурация проекта. Читает .env, даёт дефолты."""
import os
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=env_path)

# --- Пути ---
BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
LOGS_DIR = BASE_DIR / "logs"

CITIES_FILE = CONFIG_DIR / "cities.csv"
INDUSTRY_REFERENCE_FILE = DATA_DIR / "industry_reference.csv"
AIR_RAW_FILE = RAW_DIR / "air_quality.csv"
INDUSTRY_RAW_FILE = RAW_DIR / "industry_loaded.csv"
ETL_LOG_FILE = LOGS_DIR / "etl_pipeline.log"

# --- БД ---
DB_URL = os.getenv(
    "DB_URL",
    "postgresql+psycopg2://admin:secure_password_123@localhost:5433/air_quality_db",
)

# --- API ---
OPEN_METEO_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
API_TIMEOUT = int(os.getenv("API_TIMEOUT", "20"))
API_RETRIES = int(os.getenv("API_RETRIES", "3"))
API_BACKOFF = float(os.getenv("API_BACKOFF", "2.0"))
API_PAST_DAYS = int(os.getenv("API_PAST_DAYS", "92"))  # сколько дней истории тянуть

# --- Генератор справочника ---
INDUSTRY_SEED = int(os.getenv("INDUSTRY_SEED", "42"))

# --- Гарантируем наличие папок ---
for p in (CONFIG_DIR, DATA_DIR, RAW_DIR, LOGS_DIR):
    p.mkdir(parents=True, exist_ok=True)