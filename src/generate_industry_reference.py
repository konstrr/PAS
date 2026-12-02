"""
Генератор синтетического справочника промышленных объектов.
Детерминирован (seed из config) — воспроизводимость.
Города берутся из config/cities.csv, чтобы гарантировать связь с API-данными.
"""
import random
import sys
from datetime import date

import pandas as pd

from config import CITIES_FILE, INDUSTRY_REFERENCE_FILE, INDUSTRY_SEED

# Профили отраслей: (тип, диапазон мощности т/год, co2_factor, pm_emission_factor)
INDUSTRY_PROFILES = {
    "Металлургия":      ((2_000_000, 15_000_000), (1.8, 2.5), (8.0, 15.0)),
    "Химия":            ((500_000, 4_000_000),   (1.2, 2.0), (4.0, 9.0)),
    "Нефтехимия":       ((1_000_000, 8_000_000), (1.5, 2.2), (5.0, 10.0)),
    "Энергетика":       ((800_000, 6_000_000),   (2.0, 3.0), (3.0, 7.0)),
    "Цемент":           ((300_000, 2_500_000),   (1.0, 1.6), (6.0, 12.0)),
    "Целлюлоза и бумага": ((200_000, 1_500_000), (0.6, 1.2), (2.0, 5.0)),
}

# Какие отрасли характерны для каких городов (реалистичность)
CITY_INDUSTRIES = {
    "Москва":            ["Энергетика", "Химия"],
    "Санкт-Петербург":   ["Энергетика", "Металлургия"],
    "Челябинск":         ["Металлургия", "Энергетика", "Цемент"],
    "Магнитогорск":      ["Металлургия"],
    "Норильск":          ["Металлургия", "Энергетика"],
    "Новокузнецк":       ["Металлургия", "Энергетика"],
    "Липецк":            ["Металлургия", "Цемент"],
    "Череповец":         ["Металлургия", "Химия"],
    "Омск":              ["Нефтехимия", "Химия"],
    "Красноярск":        ["Металлургия", "Энергетика"],
    "Пермь":             ["Нефтехимия", "Химия"],
    "Уфа":               ["Нефтехимия", "Химия"],
}


def generate() -> pd.DataFrame:
    rng = random.Random(INDUSTRY_SEED)

    cities_df = pd.read_csv(CITIES_FILE)
    required = {"city", "region"}
    if not required.issubset(cities_df.columns):
        sys.exit(f"cities.csv должен содержать колонки {required}")

    rows = []
    obj_id = 1
    for _, city_row in cities_df.iterrows():
        city = city_row["city"]
        region = city_row["region"]
        industries = CITY_INDUSTRIES.get(city, ["Энергетика"])

        # На каждый город — 1–3 объекта
        n_objects = rng.randint(1, 3)
        for _ in range(n_objects):
            industry_type = rng.choice(industries)
            (cap_min, cap_max), (co2_min, co2_max), (pm_min, pm_max) = \
                INDUSTRY_PROFILES[industry_type]

            capacity = rng.randint(cap_min, cap_max)
            co2_factor = round(rng.uniform(co2_min, co2_max), 3)
            pm_factor = round(rng.uniform(pm_min, pm_max), 3)
            employees = max(50, int(capacity / rng.randint(8_000, 20_000)))

            rows.append({
                "id": obj_id,
                "city": city,
                "region": region,
                "industry_type": industry_type,
                "capacity_tons_year": capacity,
                "co2_factor": co2_factor,
                "pm_emission_factor": pm_factor,
                "employees": employees,
                "valid_from": date(2024, 1, 1).isoformat(),
                "valid_to": None,
                "is_current": True,
            })
            obj_id += 1

    return pd.DataFrame(rows)


if __name__ == "__main__":
    df = generate()
    df.to_csv(INDUSTRY_REFERENCE_FILE, index=False, encoding="utf-8")
    print(f"[OK] Сгенерировано {len(df)} промышленных объектов")
    print(f"[OK] Файл: {INDUSTRY_REFERENCE_FILE}")
    print(df.head(10).to_string(index=False))