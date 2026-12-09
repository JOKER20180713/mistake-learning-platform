# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
import sys
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB_NAMES = ("education.db", "education_virtual.db")

SOURCES = {
    "provinces": [
        "https://raw.githubusercontent.com/modood/Administrative-divisions-of-China/master/dist/provinces.json",
        "https://gitee.com/modood/Administrative-divisions-of-China/raw/master/dist/provinces.json",
    ],
    "cities": [
        "https://raw.githubusercontent.com/modood/Administrative-divisions-of-China/master/dist/cities.json",
        "https://gitee.com/modood/Administrative-divisions-of-China/raw/master/dist/cities.json",
    ],
    "areas": [
        "https://raw.githubusercontent.com/modood/Administrative-divisions-of-China/master/dist/areas.json",
        "https://gitee.com/modood/Administrative-divisions-of-China/raw/master/dist/areas.json",
    ],
}


def fetch_json(name: str) -> list[dict]:
    last_error: Exception | None = None
    for url in SOURCES[name]:
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # pragma: no cover - operational fallback
            last_error = exc
    raise RuntimeError(f"failed to fetch {name}: {last_error}")


def province_code(value: object) -> str:
    text = str(value or "").strip()
    return text if len(text) == 6 else f"{text[:2]}0000"


def city_code(value: object) -> str:
    text = str(value or "").strip()
    return text if len(text) == 6 else f"{text[:4]}00"


def area_code(value: object) -> str:
    return str(value or "").strip()


def name_of(row: dict) -> str:
    return str(row.get("name") or row.get("label") or "").strip()


def short_name_of(row: dict) -> str:
    return str(row.get("shortName") or row.get("short_name") or "").strip() or None


def seed_db(db_path: Path, provinces: list[dict], cities: list[dict], areas: list[dict]) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.executemany(
            "INSERT OR REPLACE INTO provinces (code, name, short_name) VALUES (?, ?, ?)",
            [(province_code(row.get("code")), name_of(row), short_name_of(row)) for row in provinces if name_of(row)],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO cities (code, name, province_code, short_name) VALUES (?, ?, ?, ?)",
            [
                (
                    city_code(row.get("code")),
                    name_of(row),
                    province_code(row.get("provinceCode") or row.get("province_code") or row.get("province")),
                    short_name_of(row),
                )
                for row in cities
                if name_of(row)
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO counties (code, name, city_code, short_name) VALUES (?, ?, ?, ?)",
            [
                (
                    area_code(row.get("code")),
                    name_of(row),
                    city_code(row.get("cityCode") or row.get("city_code") or row.get("city")),
                    short_name_of(row),
                )
                for row in areas
                if name_of(row)
            ],
        )

        # Older demo data used 110000 as both city and county. Keep schools usable
        # while moving their region references to standard Beijing codes.
        conn.execute(
            """
            UPDATE schools
            SET city_code='110100',
                county_code=CASE WHEN county_code='110000' THEN '110101' ELSE county_code END
            WHERE province_code='110000' AND city_code='110000'
            """
        )
        conn.execute("DELETE FROM counties WHERE code='110000' AND EXISTS (SELECT 1 FROM counties WHERE code='110101')")
        conn.execute("DELETE FROM cities WHERE code='110000' AND EXISTS (SELECT 1 FROM cities WHERE code='110100')")
        conn.commit()
    finally:
        conn.close()


def main() -> int:
    provinces = fetch_json("provinces")
    cities = fetch_json("cities")
    areas = fetch_json("areas")
    for db_name in DB_NAMES:
        db_path = ROOT / db_name
        if db_path.exists():
            seed_db(db_path, provinces, cities, areas)
            with sqlite3.connect(db_path) as conn:
                counts = {
                    "provinces": conn.execute("SELECT COUNT(*) FROM provinces").fetchone()[0],
                    "cities": conn.execute("SELECT COUNT(*) FROM cities").fetchone()[0],
                    "counties": conn.execute("SELECT COUNT(*) FROM counties").fetchone()[0],
                }
            print(f"{db_name}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
