import re
import logging

logger = logging.getLogger(__name__)

PRICE_PATTERN = re.compile(r"\b(\d[\d\s]{2,6}\d)\b")


def _clean_price(raw: str) -> int | None:
    cleaned = re.sub(r"\s", "", raw)
    cleaned = re.sub(r"[^\d]", "", cleaned)
    if not cleaned:
        return None
    val = int(cleaned)
    return val if val > 0 else None


def _extract_price_from_cell(cell: str) -> int | None:
    if not cell:
        return None
    match = PRICE_PATTERN.search(cell)
    if match:
        return _clean_price(match.group(1))
    digits_only = re.sub(r"[^\d]", "", cell)
    if 3 <= len(digits_only) <= 7:
        val = int(digits_only)
        return val if val > 0 else None
    return None


def parse_pdf(filepath: str) -> list[dict]:
    try:
        import pdfplumber
    except ImportError:
        logger.error("pdfplumber not installed")
        return []

    results = []
    try:
        with pdfplumber.open(filepath) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        for row in table:
                            if not row:
                                continue
                            cells = [str(c).strip() if c else "" for c in row]
                            service_name = ""
                            price = None
                            for cell in cells:
                                p = _extract_price_from_cell(cell)
                                if p and not price:
                                    price = p
                                elif len(cell) > len(service_name) and not _extract_price_from_cell(cell):
                                    service_name = cell
                            if service_name and price and price > 0:
                                results.append({"service": service_name, "price": price})
                else:
                    text = page.extract_text() or ""
                    for line in text.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        match = PRICE_PATTERN.search(line)
                        if match:
                            price_str = match.group(1)
                            service_name = line[:match.start()].strip().rstrip(".-: ")
                            price = _clean_price(price_str)
                            if service_name and price and price > 0:
                                results.append({"service": service_name, "price": price})
    except Exception as e:
        logger.error(f"PDF parse error: {e}")

    return results


def parse_excel(filepath: str) -> list[dict]:
    try:
        import openpyxl
    except ImportError:
        logger.error("openpyxl not installed")
        return []

    results = []
    try:
        wb = openpyxl.load_workbook(filepath, data_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                values = [str(c.value).strip() if c.value is not None else "" for c in row]
                if not any(values):
                    continue
                service_name = ""
                price = None
                for val in values:
                    try:
                        num = int(float(val.replace(" ", "").replace(",", ".")))
                        if 100 <= num <= 10_000_000 and not price:
                            price = num
                    except (ValueError, AttributeError):
                        if len(val) > 3 and len(val) > len(service_name):
                            service_name = val
                if service_name and price and price > 0:
                    results.append({"service": service_name, "price": price})
    except Exception as e:
        logger.error(f"Excel parse error: {e}")

    return results
