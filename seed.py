import csv
import sys
import os
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from database import SessionLocal, create_tables, Base, engine, Clinic, PriceItem
from normalizer import seed_services, get_or_create_service, CATEGORY_MAP

CSV_PATH = Path(__file__).parent / "data" / "clearmed_data.csv"


def run_seed():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_services(db)
        print("[OK] Services directory seeded")

        if not CSV_PATH.exists():
            print(f"[WARN] CSV not found: {CSV_PATH}")
            print("       Run: py generate_data.py")
            return

        clinic_cache: dict[str, int] = {}  # external_id -> clinic.id
        created = matched = unmatched = 0

        with open(CSV_PATH, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                is_active_str = row.get("is_active", "True").strip()
                if is_active_str.lower() not in ("true", "1", "yes"):
                    continue

                ext_id = row["clinic_id"].strip()
                clinic_name = row["clinic_name"].strip()
                city = row["city"].strip()
                address = row.get("address", "").strip()
                phone = row.get("phone", "").strip()
                working_hours = row.get("working_hours", "").strip()
                source_url = row.get("source_url", "").strip()

                service_raw = row["service_name_raw"].strip()
                service_norm = row.get("service_name_norm", "").strip() or service_raw
                category_csv = row.get("category", "").strip()

                price_str = row.get("price_kzt", "0").strip()
                try:
                    price = int(float(price_str))
                except ValueError:
                    continue
                if price <= 0:
                    continue

                if ext_id not in clinic_cache:
                    clinic = db.query(Clinic).filter(Clinic.external_id == ext_id).first()
                    if not clinic:
                        clinic = Clinic(
                            external_id=ext_id,
                            name=clinic_name,
                            city=city,
                            address=address or None,
                            phone=phone or None,
                            working_hours=working_hours or None,
                            source_url=source_url or None,
                        )
                        db.add(clinic)
                        db.flush()
                    clinic_cache[ext_id] = clinic.id

                clinic_id = clinic_cache[ext_id]
                service_id = get_or_create_service(service_norm, category_csv, db)

                if service_id:
                    matched += 1
                else:
                    unmatched += 1

                item = PriceItem(
                    clinic_id=clinic_id,
                    service_id=service_id,
                    service_name_raw=service_raw,
                    price_kzt=price,
                    price_type="фиксированная",
                )
                db.add(item)
                created += 1

        db.commit()
        print(f"[OK] Loaded {created} prices | normalized {matched} | new {unmatched}")
    finally:
        db.close()


if __name__ == "__main__":
    run_seed()
