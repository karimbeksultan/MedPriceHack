import os
import logging
from pathlib import Path
from datetime import datetime

from fastapi import FastAPI, Depends, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from database import get_db, create_tables, Clinic, Service, PriceItem
from normalizer import seed_services, normalize
from parser import parse_pdf, parse_excel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
UPLOADS_DIR = BASE_DIR / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)

app = FastAPI(title="MedPrice", description="Агрегатор цен на медицинские услуги Казахстана")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.on_event("startup")
def on_startup():
    from database import Base, engine, SessionLocal
    from normalizer import seed_services, get_or_create_service
    import csv

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(__import__("database").Service).count() == 0:
            seed_services(db)
            csv_path = BASE_DIR / "data" / "clearmed_data.csv"
            if csv_path.exists():
                with open(csv_path, encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    clinic_cache: dict = {}
                    for row in reader:
                        if row.get("is_active", "True").strip().lower() not in ("true", "1", "yes"):
                            continue
                        ext_id = row["clinic_id"].strip()
                        if ext_id not in clinic_cache:
                            from database import Clinic as ClinicModel
                            c = ClinicModel(
                                external_id=ext_id,
                                name=row["clinic_name"].strip(),
                                city=row["city"].strip(),
                                address=row.get("address", "").strip() or None,
                                phone=row.get("phone", "").strip() or None,
                                working_hours=row.get("working_hours", "").strip() or None,
                                source_url=row.get("source_url", "").strip() or None,
                            )
                            db.add(c)
                            db.flush()
                            clinic_cache[ext_id] = c.id
                        service_norm = row.get("service_name_norm", "").strip() or row["service_name_raw"].strip()
                        service_id = get_or_create_service(service_norm, row.get("category", ""), db)
                        price_str = row.get("price_kzt", "0").strip()
                        try:
                            price = int(float(price_str))
                        except ValueError:
                            continue
                        if price <= 0:
                            continue
                        from database import PriceItem as PriceItemModel
                        db.add(PriceItemModel(
                            clinic_id=clinic_cache[ext_id],
                            service_id=service_id,
                            service_name_raw=row["service_name_raw"].strip(),
                            price_kzt=price,
                        ))
                db.commit()
                logger.info("DB seeded from CSV")
    finally:
        db.close()


@app.on_event("startup")
def startup():
    create_tables()
    db = next(get_db())
    try:
        if db.query(Service).count() == 0:
            seed_services(db)
            logger.info("Справочник услуг создан")
        if db.query(PriceItem).count() == 0:
            logger.info("База пустая — запускаем seed...")
            from seed import run_seed
            run_seed()
    finally:
        db.close()


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/api/search")
def search(
    q: str = "",
    city: str = "",
    category: str = "",
    db: Session = Depends(get_db),
):
    query = db.query(
        PriceItem.service_name_raw,
        func.min(PriceItem.price_kzt).label("min_price"),
        func.count(func.distinct(PriceItem.clinic_id)).label("clinic_count"),
        PriceItem.service_id,
    ).filter(PriceItem.is_active == True)

    if city:
        query = query.join(Clinic).filter(Clinic.city == city)
    else:
        query = query.join(Clinic)

    if category:
        query = query.outerjoin(Service).filter(Service.category == category)
    else:
        query = query.outerjoin(Service)

    if q:
        q_lower = q.strip().lower()
        matching_service_ids = [
            svc.id for svc in db.query(Service).all()
            if q_lower in svc.name.lower() or
               any(q_lower in syn.strip().lower() for syn in (svc.synonyms or "").split(",") if syn.strip())
        ]
        filters = [PriceItem.service_name_raw.ilike(f"%{q}%")]
        if matching_service_ids:
            filters.append(PriceItem.service_id.in_(matching_service_ids))
        query = query.filter(or_(*filters))

    results = query.group_by(PriceItem.service_name_raw).order_by(func.min(PriceItem.price_kzt)).limit(50).all()

    return [
        {
            "service_name": r.service_name_raw,
            "min_price": r.min_price,
            "clinic_count": r.clinic_count,
            "service_id": r.service_id,
        }
        for r in results
    ]


@app.get("/api/prices")
def prices(service: str = "", city: str = "", db: Session = Depends(get_db)):
    if not service:
        raise HTTPException(status_code=400, detail="service обязателен")

    service_lower = service.strip().lower()

    matching_ids = [
        svc.id for svc in db.query(Service).all()
        if service_lower in svc.name.lower() or
           any(service_lower in s.strip().lower() for s in (svc.synonyms or "").split(",") if s.strip())
    ]

    filters = [PriceItem.service_name_raw.ilike(f"%{service}%")]
    if matching_ids:
        filters.append(PriceItem.service_id.in_(matching_ids))

    query = (
        db.query(PriceItem, Clinic)
        .join(Clinic)
        .filter(PriceItem.is_active == True)
        .filter(or_(*filters))
    )

    if city:
        query = query.filter(Clinic.city == city)

    rows = query.order_by(PriceItem.price_kzt).all()

    return [
        {
            "clinic_name": r.Clinic.name,
            "city": r.Clinic.city,
            "price_kzt": r.PriceItem.price_kzt,
            "price_type": r.PriceItem.price_type,
            "service_name_raw": r.PriceItem.service_name_raw,
        }
        for r in rows
    ]


@app.get("/api/cities")
def cities(db: Session = Depends(get_db)):
    rows = db.query(Clinic.city).distinct().order_by(Clinic.city).all()
    return [r.city for r in rows]


@app.get("/api/categories")
def categories(db: Session = Depends(get_db)):
    rows = db.query(Service.category).distinct().order_by(Service.category).all()
    return [r.category for r in rows]


@app.get("/api/stats")
def stats(db: Session = Depends(get_db)):
    return {
        "clinics": db.query(Clinic).count(),
        "services": db.query(Service).count(),
        "cities": db.query(Clinic.city).distinct().count(),
        "price_items": db.query(PriceItem).filter(PriceItem.is_active == True).count(),
    }


@app.post("/api/upload")
async def upload_price(file: UploadFile = File(...), db: Session = Depends(get_db)):
    filename = file.filename or "unknown"
    suffix = Path(filename).suffix.lower()

    if suffix not in (".pdf", ".xlsx", ".xls"):
        raise HTTPException(status_code=400, detail="Поддерживаются только PDF и XLSX")

    save_path = UPLOADS_DIR / f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{filename}"
    content = await file.read()
    save_path.write_bytes(content)

    clinic_name = Path(filename).stem.replace("_", " ").replace("-", " ").strip()

    try:
        if suffix == ".pdf":
            items = parse_pdf(str(save_path))
        else:
            items = parse_excel(str(save_path))
    except Exception as e:
        logger.error(f"Parse error: {e}")
        raise HTTPException(status_code=500, detail=f"Ошибка парсинга: {e}")

    clinic = db.query(Clinic).filter(Clinic.name == clinic_name).first()
    if not clinic:
        clinic = Clinic(name=clinic_name, city="Неизвестно")
        db.add(clinic)
        db.flush()

    parsed = len(items)
    matched = 0
    unmatched = 0

    for item in items:
        service_id = normalize(item["service"], db)
        if service_id:
            matched += 1
        else:
            unmatched += 1
        db.add(PriceItem(
            clinic_id=clinic.id,
            service_id=service_id,
            service_name_raw=item["service"],
            price_kzt=item["price"],
        ))

    db.commit()
    return {"parsed": parsed, "matched": matched, "unmatched": unmatched, "clinic_name": clinic_name}


@app.get("/api/unmatched")
def unmatched(db: Session = Depends(get_db)):
    rows = (
        db.query(PriceItem, Clinic)
        .join(Clinic)
        .filter(PriceItem.service_id == None)
        .order_by(PriceItem.parsed_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": r.PriceItem.id,
            "service_name_raw": r.PriceItem.service_name_raw,
            "price_kzt": r.PriceItem.price_kzt,
            "clinic_name": r.Clinic.name,
            "city": r.Clinic.city,
        }
        for r in rows
    ]


@app.get("/api/compare")
def compare(service: str = "", db: Session = Depends(get_db)):
    if not service:
        raise HTTPException(status_code=400, detail="service обязателен")

    service_lower = service.strip().lower()
    matching_ids = [
        svc.id for svc in db.query(Service).all()
        if service_lower in svc.name.lower() or
           any(service_lower in s.strip().lower() for s in (svc.synonyms or "").split(",") if s.strip())
    ]

    filters = [PriceItem.service_name_raw.ilike(f"%{service}%")]
    if matching_ids:
        filters.append(PriceItem.service_id.in_(matching_ids))

    rows = (
        db.query(PriceItem, Clinic)
        .join(Clinic)
        .filter(PriceItem.is_active == True)
        .filter(or_(*filters))
        .order_by(PriceItem.price_kzt)
        .all()
    )

    if not rows:
        raise HTTPException(status_code=404, detail="Цены не найдены")

    prices_list = [(r.PriceItem.price_kzt, r.Clinic.name, r.Clinic.city) for r in rows]
    min_price, min_clinic, min_city = prices_list[0]
    max_price, max_clinic, max_city = prices_list[-1]
    avg_price = int(sum(p for p, _, _ in prices_list) / len(prices_list))
    savings = max_price - min_price

    return {
        "service": service,
        "total_clinics": len(rows),
        "min": {"price": min_price, "clinic": min_clinic, "city": min_city},
        "max": {"price": max_price, "clinic": max_clinic, "city": max_city},
        "avg_price": avg_price,
        "savings": savings,
    }
