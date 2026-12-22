#!/usr/bin/env python3
"""Initialize database and test import pipeline"""
import sys
import os

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

# Initialize database
from database.db import init_db
init_db()
print("Database initialized successfully!")

# Test import pipeline
from app.connectors.router import OUTBOX_DIR, INBOX_DIR, process_transaction_file
from database.db import get_db
import sqlite3
from pathlib import Path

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
conn.close()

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