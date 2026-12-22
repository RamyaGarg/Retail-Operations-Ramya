"""Connector module - handles import of transaction files for Retail Operations

File exchange v2.1-r7:
- Outbox: TLOG XML v2 / TLOG JSON v3, price lists, EOD reports, shift closes
- Inbox: hub price-change receipts (ACK/REJ)
"""
import json
import os
import shutil
import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, HTTPException, UploadFile, File

from database.db import get_db

router = APIRouter()

# router.py lives at: <project>/backend/app/connectors/router.py
PROJECT_ROOT = Path(__file__).resolve().parents[3]
# File exchange folders ship inside the data package
DATA_PACKAGE_DIR = PROJECT_ROOT / "data_package_extracted" / "data_package"
OUTBOX_DIR = DATA_PACKAGE_DIR / "outbox"
INBOX_DIR = DATA_PACKAGE_DIR / "inbox"

# Generated test fixtures (project-owned, not the read-only data package)
GENERATED_FIXTURES_DIR = PROJECT_ROOT / "generated_fixtures"
GENERATED_OUTBOX = GENERATED_FIXTURES_DIR / "outbox"
GENERATED_INBOX = GENERATED_FIXTURES_DIR / "inbox"

for _d in (OUTBOX_DIR, INBOX_DIR, GENERATED_OUTBOX, GENERATED_INBOX):
    os.makedirs(_d, exist_ok=True)

# Tax rates per specification: T0=0%, T1=8%, T2=9.5%
TAX_RATES = {'T0': Decimal('0'), 'T1': Decimal('0.08'), 'T2': Decimal('0.095')}


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def parse_decimal(value, default=Decimal('0')) -> Decimal:
    """Parse string/number to Decimal, handling empty strings and invalid values"""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return default
        try:
            return Decimal(s)
        except Exception:
            return default
    try:
        return Decimal(str(value))
    except Exception:
        return default


def _store_code_to_id(store_code: str) -> int:
    """Map a Brightleaf store code (BL01/BL02) to its numeric store id"""
    return 1 if store_code == 'BL01' else 2


def _check_already_imported(filename: str) -> bool:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM imports WHERE filename = ?", (filename,))
    found = cursor.fetchone() is not None
    conn.close()
    return found


def _account_charge_activity(cursor, account_number: Any, tx_ref: Any, amount: Decimal, timestamp: str) -> None:
    """Record a business account charge activity if the account is known"""
    if not account_number or amount <= 0:
        return
    cursor.execute("SELECT 1 FROM business_accounts WHERE account_number = ?", (str(account_number),))
    if cursor.fetchone():
        cursor.execute("""
            INSERT INTO business_account_activity (
                account_number, transaction_id, ba_timestamp, amount, type
            ) VALUES (?, ?, ?, ?, 'charge')
        """, (str(account_number), str(tx_ref), timestamp or '', str(-amount)))


def _make_response(filename: str, fmt: str, status: str, accepted: int,
                   skipped: int = 0, flagged: int = 0, reason: Optional[str] = None) -> dict:
    return {
        "filename": filename, "format": fmt, "status": status,
        "accepted_count": accepted, "skipped_count": skipped,
        "flagged_count": flagged, "reason": reason,
    }


def _finish_import(filename: str, fmt: str, status: str, accepted: int,
                   skipped: int, flagged: int, import_id: int) -> None:
    """Update the processing import record with final counts"""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE imports SET status = ?, accepted_count = ?, skipped_count = ?, flagged_count = ?
        WHERE id = ?
    """, (status, accepted, skipped, flagged, import_id))
    conn.commit()
    conn.close()


def _new_import_record(filename: str, fmt: str, status: str = 'processing', accepted: int = 0) -> int:
    """Create an audit row for an import attempt.

    imports.filename is UNIQUE (idempotency: one audit record per file), so a
    re-attempted import (skip path) must NOT insert a second row. Use
    INSERT OR IGNORE and fall back to the existing row's id.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR IGNORE INTO imports (filename, format, status, processed_at, accepted_count, skipped_count, flagged_count)
        VALUES (?, ?, ?, ?, ?, 0, 0)
    """, (filename, fmt, status, datetime.now().isoformat(), accepted))
    import_id = cursor.lastrowid
    if not import_id:
        cursor.execute("SELECT MAX(id) FROM imports WHERE filename = ?", (filename,))
        row = cursor.fetchone()
        import_id = row[0] if row and row[0] is not None else -1
    conn.commit()
    conn.close()
    return import_id


def _skip_response(filename: str, fmt: str, reason: str) -> dict:
    import_id = _new_import_record(filename, fmt, 'skipped')
    return _make_response(filename, fmt, 'skipped', 0, 0, 0, reason + f" (import #{import_id})")


def _build_transaction_id(seq: int) -> str:
    return f"TXN{seq}"


def _build_shift_row_id(store_code: str, s_date: str, shift_num: int) -> str:
    return f"{store_code}_{s_date}_{shift_num}"


# ---------------------------------------------------------------------------
# TLOG parsers
# ---------------------------------------------------------------------------

def parse_tlog_xml_v2(filepath: Path):
    """Parse TLOG XML v2.1. Money as decimal strings (e.g. 3.75)."""
    transactions = []
    tree = ET.parse(filepath)
    root = tree.getroot()

    store_code = root.get('storeId') or 'BL01'
    store_id = _store_code_to_id(store_code)

    for tx_elem in root.findall('Transaction'):
        seq = int(tx_elem.get('seq', '0'))
        tx_id = _build_transaction_id(seq) if seq else f"TXN_{datetime.now().strftime('%Y%m%d%H%M%S')}"

        status_raw = (tx_elem.get('status') or 'COMPLETED').upper()
        is_cancelled = status_raw in ('VOID', 'CANCELLED')
        tx_status = 'CANCELLED' if is_cancelled else 'COMPLETE'

        type_raw = (tx_elem.get('type') or 'SALE').upper()
        tx_type = type_raw if type_raw in ('SALE', 'RETURN', 'VOID', 'NOSALE', 'CASHDROP') else 'SALE'

        # Lines with per-line tax from taxGroup rate
        lines = []
        lines_elem = tx_elem.find('Lines')
        if lines_elem is not None:
            for line_elem in lines_elem.findall('Line'):
                tax_group = line_elem.get('taxGroup', 'T0')
                tax_rate = TAX_RATES.get(tax_group, Decimal('0'))
                qty = parse_decimal(line_elem.get('qty', '1'))
                unit_price = parse_decimal(line_elem.get('unitPrice', '0'))
                if line_elem.get('amount'):
                    line_total = parse_decimal(line_elem.get('amount'))
                else:
                    line_total = (qty * unit_price).quantize(Decimal('0.01'))
                line_tax = (line_total * tax_rate).quantize(Decimal('0.01'))

                item_code = line_elem.get('itemCode') or ''
                variant_code = line_elem.get('variant') or '000'
                if not item_code:
                    dept = line_elem.get('dept') or '0'
                    item_code = f"OPEN_DEPT_{dept}"

                lines.append({
                    'item_code': item_code,
                    'variant_code': variant_code,
                    'description': line_elem.get('desc', ''),
                    'quantity': str(qty),
                    'unit_price': str(unit_price),
                    'line_total': str(line_total),
                    'tax_amount': str(line_tax),
                    'department_id': int(parse_decimal(line_elem.get('dept', '0'))),
                    'event_type': line_elem.get('lineType', '') or '',
                })

        # Totals
        total_elem = tx_elem.find('Total')
        subtotal = parse_decimal(total_elem.get('net', '0')) if total_elem is not None else Decimal('0')
        tax_total = Decimal('0')
        for t_elem in tx_elem.findall('Tax'):
            tax_total += parse_decimal(t_elem.get('amount', '0'))
        if total_elem is not None and total_elem.get('total'):
            total = parse_decimal(total_elem.get('total'))
        else:
            total = (subtotal + tax_total).quantize(Decimal('0.01'))

        # Tenders
        tenders = []
        for tender_elem in tx_elem.findall('Tender'):
            tender_type = (tender_elem.get('type') or 'cash').lower()
            if tender_type == 'card':
                reference = f"{tender_elem.get('cardType', '')} {tender_elem.get('last4', '')}".strip()
            else:
                reference = ''
            tenders.append({
                'type': tender_type,
                'amount': parse_decimal(tender_elem.get('amount', '0')),
                'reference': reference,
            })

        transactions.append({
            'id': tx_id, 'store_id': store_id, 'device_id': tx_elem.get('device', ''),
            'staff_id': tx_elem.get('staff') or None,
            'timestamp': tx_elem.get('start', ''), 'scan_num': seq,
            'type': tx_type, 'status': tx_status, 'is_cancelled': is_cancelled,
            'cancel_reason': '', 'void_reason': tx_elem.get('void_reason', ''),
            'refund_reason': tx_elem.get('refund_reason', ''),
            'no_sale_reason': tx_elem.get('no_sale_reason', ''),
            'subtotal': subtotal, 'tax_total': tax_total, 'total': total,
            'gift_card_loads': Decimal('0'), 'gift_card_redeems': Decimal('0'),
            'biz_account_charges': Decimal('0'),
            'lines': lines, 'tenders': tenders,
        })

    return transactions


def parse_tlog_json_v3(filepath: Path):
    """Parse TLOG JSON v3. Money as integer minor units (cents), ÷100."""
    with open(filepath, 'r', encoding='utf-8') as f:
        data = json.load(f)

    store_code = 'BL01' if 'BL01' in filepath.name else 'BL02'
    store_id = _store_code_to_id(store_code)

    transactions = []
    for tx_data in data.get('transactions', []):
        seq = int(parse_decimal(tx_data.get('sequenceNo')))
        tx_id = _build_transaction_id(seq) if seq else f"TXN_{datetime.now().strftime('%Y%m%d%H%M%S')}"

        tx_kind = str(tx_data.get('kind', 'sale')).lower()
        tx_state = str(tx_data.get('state', 'completed')).lower()
        if tx_kind == 'cash_drop':
            tx_type, tx_status = 'CASH_DROP', 'COMPLETE'
        elif tx_kind == 'refund':
            tx_type = 'REFUND'
            tx_status = 'COMPLETE' if tx_state == 'completed' else tx_state.upper()
        else:
            tx_type = 'SALE'
            tx_status = 'COMPLETE' if tx_state == 'completed' else tx_state.upper()

        # Lines - skip voided lines; cash drops carry no item lines
        lines = []
        if tx_kind != 'cash_drop':
            for line_data in tx_data.get('lines', []):
                if line_data.get('voided', False):
                    continue
                line_total = parse_decimal(line_data.get('extendedMinor')) / Decimal('100')
                qty = parse_decimal(line_data.get('quantity'))
                unit_price = parse_decimal(line_data.get('unitPriceMinor')) / Decimal('100')
                rate = TAX_RATES.get(line_data.get('taxCode', 'T0'), Decimal('0'))
                line_tax = (line_total * rate).quantize(Decimal('0.01'))

                item_code = line_data.get('sku') or ''
                if not item_code:
                    dept = str(line_data.get('department') or '0')
                    item_code = f"OPEN_DEPT_{dept}"
                lines.append({
                    'item_code': item_code,
                    'variant_code': line_data.get('variant') or '000',
                    'description': line_data.get('text', ''),
                    'quantity': str(qty),
                    'unit_price': str(unit_price),
                    'line_total': str(line_total),
                    'tax_amount': str(line_tax),
                    'department_id': int(parse_decimal(line_data.get('department') or 0)),
                    'event_type': line_data.get('lineType', '') or '',
                })

        # Totals from totals object (minor units)
        totals = tx_data.get('totals') or {}
        subtotal = parse_decimal(totals.get('netMinor')) / Decimal('100')
        tax_total = parse_decimal(totals.get('taxMinor')) / Decimal('100')
        total = parse_decimal(totals.get('grandMinor')) / Decimal('100')

        # Tenders
        tenders = []
        for tender_data in tx_data.get('payments', []):
            amount = parse_decimal(tender_data.get('amountMinor')) / Decimal('100')
            tender_type = str(tender_data.get('method', 'cash')).lower()
            reference = ''
            if tender_data.get('cardType'):
                reference = f"{tender_data.get('cardType')} {tender_data.get('panSuffix', '')}".strip()
            elif tender_data.get('network'):
                reference = f"{tender_data.get('network')} {tender_data.get('panSuffix', '')}".strip()
            elif tender_data.get('wallet'):
                reference = tender_data.get('wallet', '')
            elif tender_data.get('accountId'):
                reference = tender_data.get('accountId', '')
            tenders.append({'type': tender_type, 'amount': amount, 'reference': reference})

        transactions.append({
            'id': tx_id, 'store_id': store_id,
            'device_id': tx_data.get('terminal', ''),
            'staff_id': tx_data.get('operator') or None,
            'timestamp': tx_data.get('startedAt', ''), 'scan_num': seq,
            'type': tx_type, 'status': tx_status,
            'is_cancelled': tx_state == 'cancelled',
            'cancel_reason': '', 'void_reason': '',
            'refund_reason': '', 'no_sale_reason': '',
            'subtotal': subtotal, 'tax_total': tax_total, 'total': total,
            'gift_card_loads': Decimal('0'), 'gift_card_redeems': Decimal('0'),
            'biz_account_charges': Decimal('0'),
            'lines': lines, 'tenders': tenders,
        })

    return transactions


# ---------------------------------------------------------------------------
# TLOG import
# ---------------------------------------------------------------------------

def process_tlog_file(filename: str, filepath: Path) -> dict:
    """Import a TLOG file (XML v2 or JSON v3) into transactions."""
    if _check_already_imported(filename):
        return _skip_response(filename, 'tlog', 'Already imported')

    try:
        if filename.endswith('.xml'):
            transactions = parse_tlog_xml_v2(filepath)
            fmt = "v2_xml"
        elif filename.endswith('.json'):
            transactions = parse_tlog_json_v3(filepath)
            fmt = "v3_json"
        else:
            return _make_response(filename, "unknown", "failed", 0, reason=f"Unknown TLOG format: {filename}")
    except Exception as e:
        return _make_response(filename, "unknown", "failed", 0, reason=f"Parse error: {e}")

    import_id = _new_import_record(filename, fmt, 'processing')

    conn = get_db()
    cursor = conn.cursor()
    accepted = skipped = flagged = 0

    # Ensure open-department placeholder items exist
    placeholder_keys = set()
    for tx in transactions:
        for line in tx['lines']:
            if line['item_code'].startswith('OPEN_DEPT_'):
                placeholder_keys.add((line['item_code'], line['variant_code'],
                                      line.get('description') or 'Open Department',
                                      line.get('department_id')))
    for code, variant, desc, dept_id in placeholder_keys:
        cursor.execute("""
            INSERT INTO items (item_code, variant_code, description, department_id, price, tax_group)
            VALUES (?, ?, ?, ?, '0.0000', NULL)
            ON CONFLICT(item_code, variant_code) DO NOTHING
        """, (code, variant, desc, dept_id))

    for tx in transactions:
        try:
            cursor.execute("SELECT 1 FROM transactions WHERE id = ?", (tx['id'],))
            if cursor.fetchone():
                skipped += 1
                continue

            # Business account tenders
            biz_account_number = None
            biz_charge_total = Decimal('0')
            for tender in tx['tenders']:
                if tender['type'] == 'biz_acct' or tender['type'] == 'account':
                    biz_charge_total += tender['amount']
                    if tender.get('reference'):
                        biz_account_number = tender['reference']
            if biz_charge_total > 0:
                tx['biz_account_charges'] = biz_charge_total

            cursor.execute("""
                INSERT INTO transactions (
                    id, store_id, device_id, staff_id, tx_timestamp, scan_num,
                    type, status, is_cancelled, cancel_reason, void_reason,
                    refund_reason, no_sale_reason, subtotal, tax_total, total,
                    gift_card_loads, gift_card_redeems, biz_account_charges,
                    import_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                tx['id'], tx['store_id'], tx['device_id'], tx['staff_id'],
                tx['timestamp'], tx['scan_num'], tx['type'], tx['status'],
                1 if tx['is_cancelled'] else 0, tx['cancel_reason'],
                tx['void_reason'], tx['refund_reason'], tx['no_sale_reason'],
                str(tx['subtotal']), str(tx['tax_total']), str(tx['total']),
                str(tx['gift_card_loads']), str(tx['gift_card_redeems']),
                str(tx['biz_account_charges']), import_id,
            ))

            for line in tx['lines']:
                cursor.execute("""
                    INSERT INTO transaction_lines (
                        transaction_id, item_code, variant_code, description,
                        quantity, unit_price, line_total, tax_amount,
                        department_id, event_type
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    tx['id'], line['item_code'], line['variant_code'],
                    line['description'], line['quantity'], line['unit_price'],
                    line['line_total'], line['tax_amount'],
                    line['department_id'], line['event_type'],
                ))

            for tender in tx['tenders']:
                cursor.execute("""
                    INSERT INTO transaction_tenders (transaction_id, type, amount, reference)
                    VALUES (?, ?, ?, ?)
                """, (tx['id'], tender['type'], str(tender['amount']), tender.get('reference', '')))

            if tx['biz_account_charges'] > 0:
                _account_charge_activity(cursor, biz_account_number, tx['id'],
                                        tx['biz_account_charges'], tx['timestamp'])
            accepted += 1
        except Exception as e:
            flagged += 1
            conn.rollback()
            print(f"Error processing transaction {tx['id']}: {e}")
            continue

    conn.commit()
    conn.close()

    _finish_import(filename, fmt,
                   "success" if flagged == 0 else ("partial" if accepted > 0 else "failed"),
                   accepted, skipped, flagged, import_id)
    detail = f"{accepted} transactions"
    if skipped:
        detail += f", {skipped} duplicates skipped"
    if flagged:
        detail += f", {flagged} flagged"
    return _make_response(filename, fmt,
                          "success" if flagged == 0 else ("partial" if accepted > 0 else "failed"),
                          accepted, skipped, flagged, detail)


# ---------------------------------------------------------------------------
# Price list
# ---------------------------------------------------------------------------

def _parse_price_list_xml(filepath: Path) -> tuple:
    """Parse price list XML (formatVersion 2.1): departments + items to upsert."""
    tree = ET.parse(filepath)
    root = tree.getroot()

    departments = []
    for dept_elem in root.findall("./Departments/Department"):
        departments.append({
            'code': int(parse_decimal(dept_elem.get('code'))),
            'name': dept_elem.get('name', '') or '',
            'tax_group': dept_elem.get('defaultTaxGroup') or '',
            'age_restriction': int(parse_decimal(dept_elem.get('minAge', '0'))),
        })

    items = []
    for item_elem in root.findall("./Items/Item"):
        if item_elem.get('active', 'Y') == 'N':
            continue
        items.append({
            'item_code': item_elem.get('code', '') or '',
            'variant_code': item_elem.get('variant', '000') or '000',
            'description': item_elem.get('description', '') or '',
            'department_id': int(parse_decimal(item_elem.get('dept', '0'))),
            'price': parse_decimal(item_elem.get('price', '0')),
            'tax_group': item_elem.get('taxGroup') or '',
            'age_restriction': int(parse_decimal(item_elem.get('minAge', '0'))),
        })

    return departments, items


def process_price_list(filename: str, filepath: Path) -> dict:
    """Upsert departments and items from a price list file."""
    if _check_already_imported(filename):
        return _skip_response(filename, 'pricelist', 'Already imported')

    try:
        departments, items = _parse_price_list_xml(filepath)
    except Exception as e:
        return _make_response(filename, "pricelist", "failed", 0, reason=f"Parse error: {e}")

    conn = get_db()
    cursor = conn.cursor()
    for dept in departments:
        cursor.execute("""
            INSERT INTO departments (id, name, tax_group, age_restriction)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                tax_group = excluded.tax_group,
                age_restriction = excluded.age_restriction
        """, (dept['code'], dept['name'], dept['tax_group'], dept['age_restriction']))

    for item in items:
        cursor.execute("""
            INSERT INTO items (item_code, variant_code, description, department_id, price,
                               tax_group, age_restriction)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_code, variant_code) DO UPDATE SET
                description = excluded.description,
                department_id = excluded.department_id,
                price = excluded.price,
                tax_group = excluded.tax_group,
                age_restriction = excluded.age_restriction
        """, (
            item['item_code'], item['variant_code'], item['description'],
            item['department_id'], str(item['price']), item['tax_group'],
            item['age_restriction'],
        ))

    import_id = cursor.lastrowid
    cursor.execute("""
        INSERT INTO imports (filename, format, status, processed_at, accepted_count, skipped_count, flagged_count)
        VALUES (?, 'pricelist', 'success', ?, ?, 0, 0)
    """, (filename, datetime.now().isoformat(), len(items)))
    conn.commit()
    conn.close()

    return _make_response(filename, "pricelist", "success", len(items),
                          reason=f"{len(departments)} departments, {len(items)} items upserted")


# ---------------------------------------------------------------------------
# EOD and shift close reports
# ---------------------------------------------------------------------------

def process_eod_file(filename: str, filepath: Path) -> dict:
    """Import a store end-of-day report into eod_summaries."""
    if _check_already_imported(filename):
        return _skip_response(filename, 'eod', 'Already imported')

    if filename.endswith('.xml'):
        tree = ET.parse(filepath)
        root = tree.getroot()
        store_code = root.get('storeId') or 'BL01'
        s_date = root.get('businessDate') or ''
        closed = root.get('closed') or ''
        scale = Decimal('1')

        totals = root.find('Totals')
        reported_total_sales = parse_decimal(totals.get('netSales')) if totals is not None else Decimal('0')
        reported_total_tax = parse_decimal(totals.get('tax')) if totals is not None else Decimal('0')
        reported_transaction_count = int(parse_decimal(totals.get('transactions', '0'))) if totals is not None else 0

        cash_drops_elem = root.find('CashDrops')
        cash_drops = parse_decimal(cash_drops_elem.get('amount')) if cash_drops_elem is not None else Decimal('0')

        charges = []
        charges_elem = root.find('AccountCharges')
        if charges_elem is not None:
            for c in charges_elem.findall('Charge'):
                charges.append((c.get('account', ''), c.get('seq', ''), parse_decimal(c.get('amount'))))
    else:
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        store_code = data.get('store') or 'BL01'
        s_date = data.get('businessDay') or ''
        closed = data.get('closedAt') or ''
        scale = Decimal('100')

        totals = data.get('totals') or {}
        reported_total_sales = parse_decimal(totals.get('netMinor')) / scale
        reported_total_tax = parse_decimal(totals.get('taxMinor')) / scale
        reported_transaction_count = int(parse_decimal(totals.get('transactions', '0')))

        drops = data.get('cashDrops') or {}
        cash_drops = parse_decimal(drops.get('amountMinor')) / scale

        charges = [
            (c.get('accountId', ''), c.get('sequenceNo', ''), parse_decimal(c.get('amountMinor')) / scale)
            for c in (data.get('accountCharges') or [])
        ]

    store_id = _store_code_to_id(store_code)
    row_id = f"{store_code}_{s_date}_eod"

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO imports (filename, format, status, processed_at, accepted_count, skipped_count, flagged_count)
        VALUES (?, 'eod', 'processing', ?, 0, 0, 0)
    """, (filename, datetime.now().isoformat()))
    import_id = cursor.lastrowid

    cursor.execute("""
        INSERT INTO eod_summaries (
            store_id, s_date, reported_total_sales, reported_total_tax,
            reported_transaction_count, cash_drops, import_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(store_id, s_date) DO UPDATE SET
            reported_total_sales = excluded.reported_total_sales,
            reported_total_tax = excluded.reported_total_tax,
            reported_transaction_count = excluded.reported_transaction_count,
            cash_drops = excluded.cash_drops,
            import_id = excluded.import_id
    """, (store_id, s_date, str(reported_total_sales), str(reported_total_tax),
          reported_transaction_count, str(cash_drops), import_id))

    for account_number, seq, amount in charges:
        _account_charge_activity(cursor, account_number, seq, amount, closed)

    cursor.execute("""
        UPDATE imports SET status = 'success', accepted_count = 1 WHERE id = ?
    """, (import_id,))
    conn.commit()
    conn.close()

    return _make_response(filename, "eod", "success", 1,
                          reason=f"{store_code} {s_date}: {reported_transaction_count} transactions, "
                                 f"net sales {reported_total_sales}, drops {cash_drops}")


def process_shift_file(filename: str, filepath: Path) -> dict:
    """Import a shift close summary into shift_summaries."""
    if _check_already_imported(filename):
        return _skip_response(filename, 'shift', 'Already imported')

    if filename.endswith('.xml'):
        tree = ET.parse(filepath)
        root = tree.getroot()
        store_code = root.get('storeId') or 'BL01'
        s_date = root.get('businessDate') or ''
        shift_num = int(parse_decimal(root.get('shiftNo', '0')))
        closed = root.get('closed') or ''
        scale = Decimal('1')

        # Reported sales: all tenders excluding gift cards
        reported_total_sales = Decimal('0')
        tenders_elem = root.find('Tenders')
        if tenders_elem is not None:
            for t in tenders_elem.findall('Tender'):
                if t.get('type', '').upper() != 'GIFT':
                    reported_total_sales += parse_decimal(t.get('amount'))

        cash_drops_elem = root.find('CashDrops')
        cash_drops = parse_decimal(cash_drops_elem.get('amount')) if cash_drops_elem is not None else Decimal('0')

        cash_elem = root.find('Cash')
        opening_float = parse_decimal(cash_elem.get('openingFloat')) if cash_elem is not None else None
        counted_cash = parse_decimal(cash_elem.get('countedCash')) if cash_elem is not None else None

        charges = []
        charges_elem = root.find('AccountCharges')
        if charges_elem is not None:
            for c in charges_elem.findall('Charge'):
                charges.append((c.get('account', ''), c.get('seq', ''), parse_decimal(c.get('amount'))))
    else:
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        store_code = data.get('store') or 'BL01'
        s_date = data.get('businessDay') or ''
        shift_num = int(parse_decimal(data.get('shiftNo')))
        closed = data.get('closedAt') or ''
        scale = Decimal('100')

        reported_total_sales = Decimal('0')
        for p in data.get('payments') or []:
            if str(p.get('method', 'cash')).lower() != 'gift':
                reported_total_sales += parse_decimal(p.get('amountMinor')) / scale

        drops = data.get('cashDrops') or {}
        cash_drops = parse_decimal(drops.get('amountMinor')) / scale

        cash = data.get('cash') or {}
        opening_float = (parse_decimal(cash.get('openingFloatMinor')) / scale
                         if cash.get('openingFloatMinor') is not None else None)
        counted_cash = (parse_decimal(cash.get('countedMinor')) / scale
                        if cash.get('countedMinor') is not None else None)

        charges = [
            (c.get('accountId', ''), c.get('sequenceNo', ''), parse_decimal(c.get('amountMinor')) / scale)
            for c in (data.get('accountCharges') or [])
        ]

    store_id = _store_code_to_id(store_code)
    row_id = _build_shift_row_id(store_code, s_date, shift_num)

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO imports (filename, format, status, processed_at, accepted_count, skipped_count, flagged_count)
        VALUES (?, 'shift', 'processing', ?, 0, 0, 0)
    """, (filename, datetime.now().isoformat()))
    import_id = cursor.lastrowid

    cursor.execute("""
        INSERT INTO shift_summaries (
            id, store_id, s_date, shift_num, end_time,
            reported_total_sales, opening_float, counted_cash, cash_drops, import_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            end_time = excluded.end_time,
            reported_total_sales = excluded.reported_total_sales,
            opening_float = excluded.opening_float,
            counted_cash = excluded.counted_cash,
            cash_drops = excluded.cash_drops,
            import_id = excluded.import_id
    """, (row_id, store_id, s_date, shift_num, closed,
          str(reported_total_sales),
          str(opening_float) if opening_float is not None else None,
          str(counted_cash) if counted_cash is not None else None,
          str(cash_drops), import_id))

    for account_number, seq, amount in charges:
        _account_charge_activity(cursor, account_number, seq, amount, closed)

    cursor.execute("""
        UPDATE imports SET status = 'success', accepted_count = 1 WHERE id = ?
    """, (import_id,))
    conn.commit()
    conn.close()

    return _make_response(filename, "shift", "success", 1,
                          reason=f"{store_code} shift {shift_num} on {s_date}: sales {reported_total_sales}, "
                                 f"counted cash {counted_cash}, drops {cash_drops}")


# ---------------------------------------------------------------------------
# Hub price-change receipts (inbox ACK/REJ)
# Per spec: hub receipts contain ItemResult children with per-item APPLIED/REJECTED
# and errorCodes (E312, E315, etc.). We must track these and update the
# corresponding price_change_requests (or flag if no matching request exists).
# ---------------------------------------------------------------------------

def record_hub_receipt(filename: str, filepath: Path) -> dict:
    """Record an ACK/REJ receipt for hub price changes, handling ItemResult per-item outcomes."""
    if _check_already_imported(filename):
        return _skip_response(filename, 'hub_receipt', 'Already imported')

    tree = ET.parse(filepath)
    root = tree.getroot()

    if root.tag == 'ChangeAck':
        change_id = root.get('changeId') or ''
        result = (root.get('result') or 'APPLIED').upper()
        processed = root.get('processed') or datetime.now().isoformat()
    elif root.tag == 'ChangeReject':
        change_id = root.get('changeId') or ''
        processed = root.get('processed') or datetime.now().isoformat()
        result = 'REJECTED'
    else:
        change_id = root.get('change_id') or root.get('changeId') or ''
        processed = root.get('timestamp') or datetime.now().isoformat()
        result = 'REJECTED' if root.tag == 'Rejection' else 'APPLIED'

    conn = get_db()
    cursor = conn.cursor()

    # Get ItemResults if present (ChangeAck format with children)
    item_results = root.findall('.//ItemResult')

    accepted = 0
    flagged = 0
    details = []

    if item_results:
        # Per-item processing mode (ACK_BL01_CHG-20261008-0002.xml style)
        for item_elem in item_results:
            item_code = item_elem.get('code') or ''
            variant = item_elem.get('variant') or '000'
            item_result = item_elem.get('result') or 'REJECTED'
            error_code = item_elem.get('errorCode')
            error_msg = item_elem.get('message') or ''

            if item_result == 'APPLIED':
                # Update the specific price change for this item
                cursor.execute("""
                    UPDATE price_changes
                    SET status = 'Applied', processed_at = ?
                    WHERE item_code = ? AND variant_code = ? AND status = 'Pending'
                """, (processed, item_code, variant))
                if cursor.rowcount > 0:
                    accepted += 1
                    details.append(f"{item_code}/{variant}: APPLIED")
                else:
                    flagged += 1
                    details.append(f"{item_code}/{variant}: no pending change found")
            else:
                # Rejection - mark the pending change as Rejected if it exists
                cursor.execute("""
                    UPDATE price_changes
                    SET status = 'Rejected', processed_at = ?, error_message = ?
                    WHERE item_code = ? AND variant_code = ? AND status = 'Pending'
                """, (processed, f"{error_code}: {error_msg}" if error_code else error_msg,
                      item_code, variant))
                if cursor.rowcount > 0:
                    accepted += 1  # We processed it, just rejected
                    details.append(f"{item_code}/{variant}: REJECTED ({error_code})")
                else:
                    flagged += 1
                    details.append(f"{item_code}/{variant}: no matching change")
    else:
        # Whole-file result (HUBACK_PC20261001-004.xml style)
        cursor.execute("""
            UPDATE price_changes
            SET status = ?, processed_at = ?
            WHERE change_id = ? AND processed_at IS NULL
        """, ('Applied' if result == 'APPLIED' else 'Rejected', processed, change_id))
        if cursor.rowcount > 0:
            accepted = 1
        else:
            flagged = 1

    cursor.execute("""
        INSERT INTO imports (filename, format, status, processed_at, accepted_count, skipped_count, flagged_count)
        VALUES (?, 'hub_receipt', 'success', ?, ?, 0, ?)
    """, (filename, datetime.now().isoformat(), accepted, flagged))
    conn.commit()
    conn.close()

    if details:
        reason = f"{change_id}: {', '.join(details)}"
    else:
        reason = f"{change_id}: {result}"
    return _make_response(filename, "hub_receipt", "success", accepted, 0, flagged, reason)


# ---------------------------------------------------------------------------
# File dispatch
# ---------------------------------------------------------------------------

def process_transaction_file(filename: str, filepath: Path) -> dict:
    """Dispatch any exchange file to the right processor."""
    if filename.upper().startswith('PRICELIST'):
        return process_price_list(filename, filepath)
    if filename.upper().startswith('EOD'):
        return process_eod_file(filename, filepath)
    if filename.upper().startswith('SHIFT'):
        return process_shift_file(filename, filepath)
    if filename.upper().startswith(('HUBACK', 'HUBREJ', 'RECEIPT', 'ACK', 'REJ')):
        return record_hub_receipt(filename, filepath)
    if filename.upper().startswith('TLOG'):
        return process_tlog_file(filename, filepath)

    import_id = _new_import_record(filename, 'unknown', 'failed')
    return _make_response(filename, "unknown", "failed", 0,
                          reason=f"Unrecognized file type: {filename} (import #{import_id})")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/files")
async def list_outbox_files():
    """List exchange files from outbox and inbox (both data package and generated)"""
    def _list(d: Path) -> list:
        out = []
        if d.exists():
            for f in sorted(d.iterdir()):
                if f.is_file() and not f.name.startswith('.'):
                    stat = f.stat()
                    out.append({"filename": f.name, "size": stat.st_size,
                               "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()})
        return out

    outbox = _list(OUTBOX_DIR) + _list(GENERATED_OUTBOX)
    inbox = _list(INBOX_DIR) + _list(GENERATED_INBOX)
    return {"files": outbox + inbox, "outbox": outbox, "inbox": inbox}


@router.post("/import/{filename}")
async def import_file(filename: str):
    """Import a single file from outbox or inbox (checks both data package and generated)"""
    for search_dir in [OUTBOX_DIR, INBOX_DIR, GENERATED_OUTBOX, GENERATED_INBOX]:
        filepath = search_dir / filename
        if filepath.exists():
            return process_transaction_file(filename, filepath)
    raise HTTPException(status_code=404, detail="File not found in outbox or inbox")


@router.post("/import-all")
async def import_all_files():
    """Import every file from outbox + inbox (both data package and generated)"""
    results = []
    for d in (OUTBOX_DIR, INBOX_DIR, GENERATED_OUTBOX, GENERATED_INBOX):
        if d.exists():
            for f in sorted(d.iterdir()):
                if f.is_file() and not f.name.startswith('.'):
                    results.append(process_transaction_file(f.name, f))
    summary = {"total": len(results),
               "success": sum(1 for r in results if r["status"] in ("success", "skipped")),
               "failed": sum(1 for r in results if r["status"] == "failed")}
    return {"results": results, "summary": summary}


@router.post("/upload")
async def upload_and_import(file: UploadFile = File(...)):
    """Save an uploaded file into the outbox, then process it"""
    safe_name = os.path.basename(file.filename or 'upload')
    dest = OUTBOX_DIR / safe_name
    with open(dest, 'wb') as out:
        shutil.copyfileobj(file.file, out)
    return process_transaction_file(safe_name, dest)


@router.post("/replay/{filename}")
async def replay_file(filename: str):
    """Move a file from generated_fixtures to outbox for replay (simulator support)."""
    src = GENERATED_OUTBOX / filename
    if src.exists():
        dest = OUTBOX_DIR / filename
        shutil.copy2(src, dest)
        return {"status": "success", "message": f"Replayed {filename} to outbox"}
    return {"status": "error", "message": f"File not found in generated fixtures: {filename}"}


@router.get("/imports-stats")
async def imports_stats():
    """Counts for dashboard tiles"""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT status, COUNT(*) FROM imports GROUP BY status")
    by_status = {row[0]: row[1] for row in cursor.fetchall()}
    cursor.execute("SELECT COUNT(*) FROM transactions")
    tx_count = cursor.fetchone()[0]

    # Sales totals
    cursor.execute("SELECT COALESCE(SUM(total), '0.00') FROM transactions WHERE is_cancelled = 0")
    total_sales = cursor.fetchone()[0]

    # Transaction counts
    cursor.execute("SELECT COUNT(*) FROM transactions WHERE is_cancelled = 0 AND status = 'COMPLETE'")
    completed_tx = cursor.fetchone()[0]

    conn.close()

    return {
        "imports_total": sum(by_status.values()),
        "by_status": by_status,
        "transactions": tx_count,
        "total_sales": total_sales,
        "completed_transactions": completed_tx
    }
