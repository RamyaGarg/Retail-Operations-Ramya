#!/usr/bin/env python3
"""Test the import pipeline with the two sample TLOG files"""
import sys
import os
import json
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

from app.connectors.router import OUTBOX_DIR, INBOX_DIR, process_transaction_file, _check_already_imported
from database.db import get_db
import sqlite3

# Ensure DB exists and has items
if not os.path.exists('retail.db'):
    print("Creating new database...")
    conn = sqlite3.connect('retail.db')
    conn.execute("PRAGMA foreign_keys = ON;")

    # Minimal tables
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS stores (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, location TEXT);
    CREATE TABLE IF NOT EXISTS departments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, tax_group TEXT, age_restriction INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS items (item_code TEXT NOT NULL, variant_code TEXT NOT NULL, description TEXT NOT NULL, department_id INTEGER REFERENCES departments(id), price TEXT NOT NULL, tax_group TEXT, age_restriction INTEGER DEFAULT 0, cost TEXT, PRIMARY KEY (item_code, variant_code));
    CREATE TABLE IF NOT EXISTS imports (id INTEGER PRIMARY KEY AUTOINCREMENT, filename VARCHAR(255) UNIQUE NOT NULL, format VARCHAR(20), processed_at TEXT DEFAULT CURRENT_TIMESTAMP, status VARCHAR(20), reason TEXT, accepted_count INTEGER DEFAULT 0, skipped_count INTEGER DEFAULT 0, flagged_count INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS transactions (id TEXT PRIMARY KEY, store_id INTEGER NOT NULL, device_id TEXT NOT NULL, staff_id TEXT, tx_timestamp TEXT NOT NULL, scan_num INTEGER, type TEXT, status TEXT, is_cancelled INTEGER DEFAULT 0, cancel_reason TEXT, void_reason TEXT, refund_reason TEXT, no_sale_reason TEXT, subtotal TEXT NOT NULL, tax_total TEXT NOT NULL, total TEXT NOT NULL, gift_card_loads TEXT DEFAULT '0.0000', gift_card_redeems TEXT DEFAULT '0.0000', biz_account_charges TEXT DEFAULT '0.0000', import_id INTEGER REFERENCES imports(id));
    CREATE TABLE IF NOT EXISTS transaction_lines (id INTEGER PRIMARY KEY AUTOINCREMENT, transaction_id TEXT NOT NULL, item_code TEXT NOT NULL, variant_code TEXT NOT NULL, description TEXT, quantity TEXT NOT NULL, unit_price TEXT NOT NULL, line_total TEXT NOT NULL, tax_amount TEXT NOT NULL, department_id INTEGER REFERENCES departments(id), event_type TEXT, FOREIGN KEY (transaction_id) REFERENCES transactions(id), FOREIGN KEY (item_code, variant_code) REFERENCES items(item_code, variant_code));
    CREATE TABLE IF NOT EXISTS transaction_tenders (id INTEGER PRIMARY KEY AUTOINCREMENT, transaction_id TEXT NOT NULL, type TEXT, amount TEXT NOT NULL, reference TEXT, FOREIGN KEY (transaction_id) REFERENCES transactions(id));
    """)
    conn.commit()
    conn.close()

# Seed items first
conn = get_db()
cursor = conn.cursor()

# Seed departments
for dept_id, dept_name, tax_group in [(1, 'Grocery', 'T0'), (2, 'Dairy', 'T1'), (3, 'Beverage', 'T1'), (4, 'Snacks', 'T0')]:
    cursor.execute("INSERT OR IGNORE INTO departments (id, name, tax_group) VALUES (?, ?, ?)", (dept_id, dept_name, tax_group))

# Seed items
for code, variant, desc, dept_id, price, tax_group in [
    ('ITM001', '000', 'Granola Bars 10ct', 4, '2.5000', 'T0'),
    ('ITM004', '000', 'Bottled Water 500ml', 3, '1.9900', 'T0'),
    ('MIL001', '000', 'Milk 1L', 2, '2.4900', 'T1'),
    ('DRK001', '000', 'Cola 355ml', 3, '2.9900', 'T1'),
]:
    cursor.execute("INSERT OR IGNORE INTO items (item_code, variant_code, description, department_id, price, tax_group) VALUES (?, ?, ?, ?, ?, ?)", (code, variant, desc, dept_id, price, tax_group))

conn.commit()

# Copy sample TLOG files to outbox
outbox = Path('backend/data_package_extracted/data_package/outbox')
inbox = Path('backend/data_package_extracted/data_package/inbox')

import shutil
if outbox.exists():
    for f in outbox.iterdir():
        if f.is_file():
            shutil.copy2(f, OUTBOX_DIR / f.name)
            print(f"Copied {f.name} to outbox")

if inbox.exists():
    for f in inbox.iterdir():
        if f.is_file():
            shutil.copy2(f, INBOX_DIR / f.name)
            print(f"Copied {f.name} to inbox")

conn.close()

print(f"\nOutbox files: {[f.name for f in OUTBOX_DIR.iterdir() if f.is_file()]}")
print(f"Inbox files: {[f.name for f in INBOX_DIR.iterdir() if f.is_file()]}")

# Test importing TLOG files
for filename in ["TLOG_BL01_000001.xml", "TLOG_BL01_000002.json"]:
    filepath = OUTBOX_DIR / filename
    if filepath.exists():
        print(f"\n=== Processing {filename} ===")
        result = process_transaction_file(filename, filepath)
        print(f"Result: status={result['status']}, accepted={result['accepted_count']}, skipped={result['skipped_count']}, flagged={result['flagged_count']}")
        print(f"Reason: {result.get('reason', 'N/A')[:100]}")
    else:
        print(f"\n{filename} not found in outbox")

# Also test inbox ACK/REJ
for filename in ["HUBACK_PC20261001-001.xml", "HUBREJ_PC20261001-002.xml"]:
    filepath = INBOX_DIR / filename
    if filepath.exists():
        print(f"\n=== Processing {filename} ===")
        from app.connectors.router import record_hub_receipt
        result = record_hub_receipt(filename, filepath)
        print(f"Result: status={result['status']}, accepted={result['accepted_count']}")
        print(f"Reason: {result.get('reason', 'N/A')}")

print("\n=== Test complete ===")