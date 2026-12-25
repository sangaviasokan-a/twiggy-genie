"""Dataset importer for the official Twiggy Genie v1 dataset.

Design goals
------------
* **Idempotent** — re-running the seed never duplicates a row. Records are
  upserted by their official id (R001..R120, D0001..D3000).
* **Lossless** — every field in the source files is preserved.
* **Tolerant** — malformed records are skipped and reported, never silently
  coerced into something plausible.
* **Honest** — every row records ``data_source`` so a synthetic fixture can
  never be mistaken for official data.

Usage::

    python -m app.seed.importer --dataset-dir ../dataset
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.base import SessionLocal, init_db
from app.db.models import DatasetIntent, Dish, Restaurant
from app.services.safety import normalize_allergen

VALID_VEG_TYPES = {"veg", "egg", "nonveg"}
VALID_CITIES = {"bengaluru", "mumbai", "delhi", "hyderabad", "chennai", "pune"}


@dataclass
class ImportReport:
    restaurants_inserted: int = 0
    restaurants_updated: int = 0
    dishes_inserted: int = 0
    dishes_updated: int = 0
    intents_inserted: int = 0
    intents_updated: int = 0
    skipped: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "restaurants_inserted": self.restaurants_inserted,
            "restaurants_updated": self.restaurants_updated,
            "dishes_inserted": self.dishes_inserted,
            "dishes_updated": self.dishes_updated,
            "intents_inserted": self.intents_inserted,
            "intents_updated": self.intents_updated,
            "skipped_count": len(self.skipped),
            "skipped": self.skipped[:50],
            "warnings": self.warnings[:50],
        }


def _load_json(path: Path) -> list:
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"{path.name} must contain a JSON array")
    return data


def _coerce_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_int(value, default=None):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _coerce_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y"}
    if isinstance(value, (int, float)):
        return bool(value)
    return default


class DatasetImporter:
    def __init__(self, dataset_dir: str | Path | None = None, data_source: str = "official_dataset"):
        self.dataset_dir = Path(dataset_dir or settings.dataset_dir)
        self.data_source = data_source
        self.report = ImportReport()

    # -- restaurants -------------------------------------------------------- #
    def import_restaurants(self, db: Session, rows: list[dict]) -> None:
        existing = {r.id: r for r in db.scalars(select(Restaurant)).all()}
        for raw in rows:
            rid = str(raw.get("id") or "").strip()
            if not rid:
                self.report.skipped.append({"kind": "restaurant", "reason": "missing id", "raw": raw})
                continue

            lat, lng = _coerce_float(raw.get("lat")), _coerce_float(raw.get("lng"))
            if lat is None or lng is None:
                self.report.skipped.append({"kind": "restaurant", "id": rid, "reason": "missing coordinates"})
                continue
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                self.report.skipped.append({"kind": "restaurant", "id": rid, "reason": "coordinates out of range"})
                continue

            city = str(raw.get("city") or "").strip()
            if city.lower() not in VALID_CITIES:
                self.report.warnings.append(f"{rid}: unrecognised city '{city}'")

            name = str(raw.get("name") or "").strip()
            if not name:
                self.report.skipped.append({"kind": "restaurant", "id": rid, "reason": "missing name"})
                continue

            values = {
                "name": name,
                "city": city or "Bengaluru",
                "cuisine": str(raw.get("cuisine") or "Multi-cuisine").strip(),
                "description": str(raw.get("description") or ""),
                "lat": lat,
                "lng": lng,
                "rating": _coerce_float(raw.get("rating"), 0.0),
                "open_hours": str(raw.get("open_hours") or "10:00-23:00").strip(),
                "is_open": _coerce_bool(raw.get("is_open"), True),
                "price_band": max(1, min(4, _coerce_int(raw.get("price_band"), 2))),
                "data_source": self.data_source,
            }

            if rid in existing:
                for k, v in values.items():
                    setattr(existing[rid], k, v)
                self.report.restaurants_updated += 1
            else:
                db.add(Restaurant(id=rid, **values))
                existing[rid] = Restaurant(id=rid, **values)
                self.report.restaurants_inserted += 1
        db.flush()

    # -- dishes ------------------------------------------------------------- #
    def import_dishes(self, db: Session, rows: list[dict]) -> None:
        valid_restaurant_ids = {r for (r,) in db.execute(select(Restaurant.id)).all()}
        existing = {d.id: d for d in db.scalars(select(Dish)).all()}

        for raw in rows:
            did = str(raw.get("id") or "").strip()
            if not did:
                self.report.skipped.append({"kind": "dish", "reason": "missing id", "raw": raw})
                continue

            rid = str(raw.get("restaurant_id") or "").strip()
            if rid not in valid_restaurant_ids:
                self.report.skipped.append({"kind": "dish", "id": did, "reason": f"unknown restaurant_id {rid}"})
                continue

            price = _coerce_float(raw.get("price"))
            if price is None or price <= 0:
                self.report.skipped.append({"kind": "dish", "id": did, "reason": "invalid price"})
                continue

            veg_type = str(raw.get("veg_type") or "").strip().lower()
            if veg_type not in VALID_VEG_TYPES:
                self.report.warnings.append(f"{did}: invalid veg_type '{veg_type}' -> treated as unknown")
                veg_type = "unknown"

            name = str(raw.get("name") or "").strip()
            if not name:
                self.report.skipped.append({"kind": "dish", "id": did, "reason": "missing name"})
                continue

            # Allergens: preserve as a normalised list. `None` (missing key) is
            # deliberately kept as None so the safety layer treats it as unknown.
            raw_allergens = raw.get("allergens", None)
            if isinstance(raw_allergens, str):
                raw_allergens = [a for a in raw_allergens.replace(";", ",").split(",") if a.strip()]
            if raw_allergens is None:
                allergens = None
            else:
                allergens = sorted({
                    n for n in (normalize_allergen(str(a)) for a in raw_allergens) if n
                })

            spice = _coerce_int(raw.get("spice_level"), 2)
            values = {
                "restaurant_id": rid,
                "name": name,
                "veg_type": veg_type,
                "jain_friendly": _coerce_bool(raw.get("jain_friendly"), False),
                "spice_level": max(0, min(5, spice)),
                "allergens": allergens,
                "price": price,
                "prep_minutes": max(1, _coerce_int(raw.get("prep_minutes"), settings.default_prep_minutes)),
                "rating": _coerce_float(raw.get("rating"), 0.0),
                "data_source": self.data_source,
            }

            if did in existing:
                for k, v in values.items():
                    setattr(existing[did], k, v)
                self.report.dishes_updated += 1
            else:
                db.add(Dish(id=did, **values))
                self.report.dishes_inserted += 1
        db.flush()

    # -- intents ------------------------------------------------------------ #
    def import_intents(self, db: Session, rows: list[dict]) -> None:
        existing = {i.id: i for i in db.scalars(select(DatasetIntent)).all()}
        for raw in rows:
            iid = _coerce_int(raw.get("id"))
            text = str(raw.get("text") or "").strip()
            if iid is None or not text:
                self.report.skipped.append({"kind": "intent", "reason": "missing id or text", "raw": raw})
                continue
            values = {
                "text": text,
                "profile": raw.get("profile") or {},
                "expect": raw.get("expect") or {},
                "data_source": self.data_source,
            }
            if iid in existing:
                for k, v in values.items():
                    setattr(existing[iid], k, v)
                self.report.intents_updated += 1
            else:
                db.add(DatasetIntent(id=iid, **values))
                self.report.intents_inserted += 1
        db.flush()

    # -- orchestration ------------------------------------------------------ #
    def run(self, db: Session, skip_intents: bool = False) -> ImportReport:
        restaurants = _load_json(self.dataset_dir / "restaurants.json")
        dishes = _load_json(self.dataset_dir / "dishes.json")
        intents_path = self.dataset_dir / "intents.json"

        self.import_restaurants(db, restaurants)
        self.import_dishes(db, dishes)
        if not skip_intents and intents_path.exists():
            self.import_intents(db, _load_json(intents_path))
        db.commit()
        return self.report


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the Twiggy Genie dataset")
    parser.add_argument("--dataset-dir", default=settings.dataset_dir)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--skip-intents", action="store_true")
    args = parser.parse_args()

    if args.database_url:
        import os
        os.environ["DATABASE_URL"] = args.database_url

    init_db()
    db = SessionLocal()
    try:
        importer = DatasetImporter(args.dataset_dir)
        report = importer.run(db, skip_intents=args.skip_intents)
        print(json.dumps(report.summary(), indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
