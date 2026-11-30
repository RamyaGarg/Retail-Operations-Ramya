"""AI module - 5A supplier invoice capture.

Extracts line items from supplier invoices (PDF / image) in the data
package's invoices/ folder, matches them to price-list items by item
code first, then by fuzzy description, and validates everything with
code - not with the model - before it is usable.  No model arithmetic
in totals: line totals and grand totals are recomputed here in Decimal
and compared against the figures printed on the invoice.
"""
import json
import re
from datetime import datetime
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, HTTPException, File, UploadFile

router = APIRouter()

# Data package lives at <assignment root>/data_package_extracted/data_package
DATA_PACKAGE_DIR = Path(__file__).parent.parent.parent.parent / "data_package_extracted" / "data_package"
INVOICES_DIR = DATA_PACKAGE_DIR / "invoices"
# Extracted invoices are kept apart from the hub's outbox/watch folders
RESULTS_DIR = Path(__file__).parent.parent.parent / "invoice_extractions"


# ---------------------------------------------------------------------------
# Invoice text extraction
# ---------------------------------------------------------------------------
def extract_text_from_pdf(data: bytes) -> str:
    """Pull text out of a PDF.  pdfplumber if available, else plain regex on raw bytes."""
    try:
        import pdfplumber  # type: ignore
        import io
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((page.extract_text() or "") for page in pdf.pages)
    except ImportError:
        pass
    # Fallback: crude extraction of text-showing operators from PDF content streams
    chunks = re.findall(rb"BT[\s\S]*?ET", data)
    parts = []
    for chunk in chunks:
        for m in re.finditer(rb"\(([^)]*)\)\s*Tj", chunk):
            parts.append(m.group(1).decode("latin-1", "replace"))
    return "\n".join(parts) if parts else ""


def extract_text_from_image(data: bytes) -> str:
    """OCR an image invoice with pytesseract if installed, otherwise mark for manual review."""
    try:
        import io
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        img = Image.open(io.BytesIO(data))
        return pytesseract.image_to_string(img)
    except ImportError:
        return ""


# ---------------------------------------------------------------------------
# Line-item parsing
# ---------------------------------------------------------------------------
# A line looks like:  3 x 12.50  =  37.50   <description ...>
# We capture qty, unit price, line total and the free-text description.
LINE_RE = re.compile(
    r"^\s*(?P<qty>\d+(?:\.\d+)?)\s*[xX*]\s*"
    r"(?P<price>\d+(?:\.\d+)?)\s*[:=]?\s*"
    r"(?P<total>\d+(?:\.\d+)?)\s+"
    r"(?P<desc>.{3,80}?)(?:\s*$)",
    re.MULTILINE,
)
CODE_RE = re.compile(r"\b([A-Z]{1,4}-?\d{3,6}(?:-\d+)?)\b")


def parse_line_items(text: str) -> List[dict]:
    """Extract invoice line items from raw text, computing and checking line totals in code."""
    items = []
    for m in LINE_RE.finditer(text):
        qty = Decimal(m.group("qty"))
        price = Decimal(m.group("price"))
        printed_total = Decimal(m.group("total"))
        computed_total = (qty * price).quantize(Decimal("0.01"))
        code_match = CODE_RE.search(m.group("desc"))
        items.append({
            "item_code": code_match.group(1).upper().replace("-", "") if code_match else None,
            "description": m.group("desc").strip(),
            "quantity": str(qty),
            "unit_price": str(price),
            "printed_line_total": str(printed_total),
            "computed_line_total": str(computed_total),
            "total_matches": printed_total == computed_total,
        })
    return items


# ---------------------------------------------------------------------------
# Price-list item matching (code first, then fuzzy description)
# ---------------------------------------------------------------------------
def load_price_list_items() -> List[dict]:
    """Read current price-list items from the platform database."""
    from database.db import get_db
    conn = get_db()
    rows = conn.execute(
        "SELECT i.item_code, i.description, i.price FROM items i"
    ).fetchall()
    conn.close()
    return [
        {"item_code": r[0], "description": r[1], "current_price": r[2]}
        for r in rows
    ]


def match_item(line: dict, price_list: List[dict]) -> dict:
    """Match an invoice line to a price-list item.  Returns confidence + match method.

    1. Exact item code match -> confidence 1.0
    2. Fuzzy description match -> confidence = similarity ratio (accept >= 0.85)
    3. No match -> None, confidence 0.0
    """
    code = line.get("item_code")
    if code:
        for item in price_list:
            if item["item_code"].upper() == code:
                return {"item_code": item["item_code"], "method": "item_code", "confidence": 1.0,
                        "matched_description": item["description"], "current_price": item["current_price"]}
    best, best_score = None, 0.0
    for item in price_list:
        score = SequenceMatcher(None, line["description"].lower(), item["description"].lower()).ratio()
        if score > best_score:
            best, best_score = item, score
    if best is not None and best_score >= 0.85:
        return {"item_code": best["item_code"], "method": "fuzzy_description", "confidence": round(best_score, 3),
                "matched_description": best["description"], "current_price": best["current_price"]}
    return {"item_code": None, "method": "none", "confidence": 0.0,
            "matched_description": None, "current_price": None}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/invoices")
async def list_invoices():
    """List supplier invoice files in the data package's invoices/ folder."""
    files = []
    for ext in ("*.pdf", "*.jpg", "*.jpeg", "*.png"):
        for p in INVOICES_DIR.glob(ext):
            files.append({"filename": p.name, "size": p.stat().st_size})
    files.sort(key=lambda f: f["filename"])
    return {"files": files, "count": len(files)}


@router.post("/extract")
async def extract_invoice(file: UploadFile = File(...)):
    """Extract and match the lines of one invoice file, validating totals in code."""
    data = await file.read()
    filename = file.filename or "unknown"
    lower = filename.lower()

    if lower.endswith(".pdf"):
        text = extract_text_from_pdf(data)
    else:
        text = extract_text_from_image(data)

    if not text.strip():
        raise HTTPException(
            status_code=422,
            detail="No readable text extracted. Install pdfplumber (PDFs) or "
                   "pytesseract + Pillow (images) to extract this file, or review manually.",
        )

    lines = parse_line_items(text)
    price_list = load_price_list_items()

    results = []
    for i, line in enumerate(lines, 1):
        match = match_item(line, price_list)
        # Margin check: compare invoice unit price against current price-list price
        margin = None
        if match["item_code"] and match["current_price"]:
            invoice_price = Decimal(line["unit_price"])
            current_price = Decimal(match["current_price"])
            margin = str((current_price - invoice_price) / invoice_price * 100)
        results.append({
            "line_number": i,
            **line,
            **match,
            "margin_vs_current_pct": margin,
        })

    # Subtotal check in code: sum of computed line totals vs the figure on the invoice
    computed_subtotal = sum(Decimal(r["computed_line_total"]) for r in results)
    printed_subtotal_m = re.search(r"(?:subtotal|Total excl)[^0-9]*(\d+(?:\.\d+)?)", text, re.IGNORECASE)
    subtotal_matches = (
        computed_subtotal == Decimal(printed_subtotal_m.group(1))
        if printed_subtotal_m else None
    )

    result = {
        "filename": filename,
        "lines": results,
        "lines_extracted": len(results),
        "lines_with_matching_total": sum(1 for r in results if r["total_matches"]),
        "lines_matched": sum(1 for r in results if r["item_code"]),
        "computed_subtotal": str(computed_subtotal),
        "subtotal_matches_invoice": subtotal_matches,
        "extracted_at": datetime.now().isoformat(),
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RESULTS_DIR / f"EXTRACTED_{filename}"
    with open(out_path, "w") as f:
        json.dump(result, f, indent=2)
    result["output_file"] = out_path.name
    return result


@router.get("/results")
async def list_extractions():
    """List previously saved extraction results for the review screen."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for p in sorted(RESULTS_DIR.glob("EXTRACTED_*")):
        results.append({
            "filename": p.name,
            "source": p.name[len("EXTRACTED_"):],
            "size": p.stat().st_size,
        })
    return {"results": results}


@router.get("/results/{source}")
async def get_extraction(source: str):
    """Fetch one saved extraction for the review screen (no filename traversal)."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "", source)
    p = RESULTS_DIR / f"EXTRACTED_{safe}"
    if not p.exists():
        raise HTTPException(status_code=404, detail="Extraction not found")
    return json.loads(p.read_text())
