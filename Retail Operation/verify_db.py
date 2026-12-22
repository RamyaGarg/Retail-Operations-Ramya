#!/usr/bin/env python3
"""Verify database and test import"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

# Initialize database
from database.db import init_db
init_db()
print("Database initialized successfully!")

# Check tables
import sqlite3
conn = sqlite3.connect(os.path.join(BASE_DIR if 'BASE_DIR' in dir() else '.', 'retail.db'))
cursor = conn.cursor()

tables = ['stores', 'departments', 'staff', 'devices', 'items', 'imports',
          'transactions', 'transaction_lines', 'transaction_tenders',
          'shift_summaries', 'eod_summaries', 'business_accounts',
          'business_account_activity', 'price_changes', 'sales_targets', 'promotions', 'staff_shifts']

for t in tables:
    cursor.execute(f"SELECT COUNT(*) FROM {t}")
    count = cursor.fetchone()[0]
    print(f"  {t}: {count} rows")

conn.close()
print("\nAll tables verified!")