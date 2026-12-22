import sqlite3
import os
import csv
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "retail.db")

# Path to data package - 3 levels up from this file + data_package_extracted/data_package
DATA_PACKAGE_DIR = Path(__file__).parent.parent.parent / "data_package_extracted" / "data_package"


def get_db(timeout=30):
    conn = sqlite3.connect(DB_PATH, timeout=timeout)
    conn.row_factory = sqlite3.Row
    # Wait up to `timeout` seconds for a write lock instead of failing
    # immediately with "database is locked" when another connection is
    # mid-write.
    conn.execute("PRAGMA busy_timeout = 30000;")
    return conn


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # Enable foreign keys
    cursor.execute("PRAGMA foreign_keys = ON;")

    cursor.executescript("""
    CREATE TABLE IF NOT EXISTS stores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        location TEXT
    );

    CREATE TABLE IF NOT EXISTS departments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        tax_group TEXT,
        age_restriction INTEGER DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS staff (
        id TEXT PRIMARY KEY,
        store_id INTEGER REFERENCES stores(id),
        name TEXT NOT NULL,
        role TEXT
    );

    CREATE TABLE IF NOT EXISTS devices (
        store_id INTEGER NOT NULL,
        id TEXT NOT NULL,
        type TEXT,
        name TEXT,
        PRIMARY KEY (store_id, id)
    );

    CREATE TABLE IF NOT EXISTS items (
        item_code TEXT NOT NULL,
        variant_code TEXT NOT NULL,
        description TEXT NOT NULL,
        department_id INTEGER REFERENCES departments(id),
        price TEXT NOT NULL,
        tax_group TEXT,
        age_restriction INTEGER DEFAULT 0,
        cost TEXT,
        PRIMARY KEY (item_code, variant_code)
    );

    -- Imports & Audit
    CREATE TABLE IF NOT EXISTS imports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename VARCHAR(255) UNIQUE NOT NULL,
        format VARCHAR(20), -- v2_xml, v3_json, pricelist, summary
        processed_at TEXT DEFAULT CURRENT_TIMESTAMP,
        status VARCHAR(20), -- success, partial, failed, quarantined
        reason TEXT,
        accepted_count INTEGER DEFAULT 0,
        skipped_count INTEGER DEFAULT 0,
        flagged_count INTEGER DEFAULT 0
    );

    -- Transaction Data
    CREATE TABLE IF NOT EXISTS transactions (
        id TEXT PRIMARY KEY,
        store_id INTEGER NOT NULL,
        device_id TEXT NOT NULL,
        staff_id TEXT,
        tx_timestamp TEXT NOT NULL,
        scan_num INTEGER,
        type TEXT,
        status TEXT,
        is_cancelled INTEGER DEFAULT 0,
        cancel_reason TEXT,
        void_reason TEXT,
        refund_reason TEXT,
        no_sale_reason TEXT,
        subtotal TEXT NOT NULL,
        tax_total TEXT NOT NULL,
        total TEXT NOT NULL,
        gift_card_loads TEXT DEFAULT '0.0000',
        gift_card_redeems TEXT DEFAULT '0.0000',
        biz_account_charges TEXT DEFAULT '0.0000',
        import_id INTEGER REFERENCES imports(id)
    );

    CREATE TABLE IF NOT EXISTS transaction_lines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT NOT NULL,
        item_code TEXT NOT NULL,
        variant_code TEXT NOT NULL,
        description TEXT,
        quantity TEXT NOT NULL,
        unit_price TEXT NOT NULL,
        line_total TEXT NOT NULL,
        tax_amount TEXT NOT NULL,
        department_id INTEGER REFERENCES departments(id),
        event_type TEXT,
        FOREIGN KEY (transaction_id) REFERENCES transactions(id),
        FOREIGN KEY (item_code, variant_code) REFERENCES items(item_code, variant_code)
    );

    CREATE TABLE IF NOT EXISTS transaction_tenders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT NOT NULL,
        type TEXT,
        amount TEXT NOT NULL,
        reference TEXT,
        FOREIGN KEY (transaction_id) REFERENCES transactions(id)
    );

    -- Summaries
    CREATE TABLE IF NOT EXISTS shift_summaries (
        id TEXT PRIMARY KEY,
        store_id INTEGER NOT NULL,
        s_date TEXT NOT NULL,
        shift_num INTEGER,
        start_time TEXT,
        end_time TEXT,
        reported_total_sales TEXT,
        reported_total_tax TEXT,
        opening_float TEXT,
        counted_cash TEXT,
        cash_drops TEXT,
        import_id INTEGER REFERENCES imports(id),
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    CREATE TABLE IF NOT EXISTS eod_summaries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        store_id INTEGER NOT NULL,
        s_date TEXT NOT NULL,
        reported_total_sales TEXT,
        reported_total_tax TEXT,
        reported_transaction_count INTEGER,
        opening_float TEXT,
        counted_cash TEXT,
        cash_drops TEXT,
        import_id INTEGER REFERENCES imports(id),
        UNIQUE(store_id, s_date),
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    -- Business Accounts
    CREATE TABLE IF NOT EXISTS business_accounts (
        account_number TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        credit_limit TEXT
    );

    CREATE TABLE IF NOT EXISTS business_account_activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_number TEXT NOT NULL,
        transaction_id TEXT NOT NULL,
        ba_timestamp TEXT NOT NULL,
        amount TEXT NOT NULL,
        type TEXT,
        FOREIGN KEY (account_number) REFERENCES business_accounts(account_number),
        FOREIGN KEY (transaction_id) REFERENCES transactions(id)
    );

    -- Price Change Tracking
    CREATE TABLE IF NOT EXISTS price_changes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        change_id VARCHAR(100) UNIQUE,
        item_code TEXT,
        variant_code TEXT,
        old_price TEXT,
        new_price TEXT,
        status VARCHAR(20), -- Pending, Applied, Rejected
        reason TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        processed_at TEXT,
        FOREIGN KEY (item_code, variant_code) REFERENCES items(item_code, variant_code)
    );

    -- Sales targets
    CREATE TABLE IF NOT EXISTS sales_targets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        store_id INTEGER NOT NULL,
        period_start TEXT NOT NULL,
        period_end TEXT NOT NULL,
        sales_target TEXT NOT NULL,
        actual_sales TEXT DEFAULT '0.0000',
        attainment_pct TEXT DEFAULT '0.00',
        variance TEXT DEFAULT '0.00',
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    -- Promotions
    CREATE TABLE IF NOT EXISTS promotions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        discount_pct TEXT NOT NULL,
        store_id INTEGER,
        uplift_pct TEXT DEFAULT '0.00',
        transactions INTEGER DEFAULT 0,
        revenue TEXT DEFAULT '0.0000',
        items_sold INTEGER DEFAULT 0,
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    -- Staff shifts
    CREATE TABLE IF NOT EXISTS staff_shifts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        staff_id TEXT NOT NULL,
        store_id INTEGER NOT NULL,
        shift_date TEXT NOT NULL,
        hours_worked TEXT NOT NULL DEFAULT '0.00',
        FOREIGN KEY (staff_id) REFERENCES staff(id),
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    -- Import flags: unknown items/departments/registers are flagged, not dropped
    CREATE TABLE IF NOT EXISTS import_flags (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        import_id INTEGER REFERENCES imports(id),
        transaction_id TEXT,
        entity_type TEXT NOT NULL,   -- item | department | device | staff
        entity_key TEXT NOT NULL,
        message TEXT
    );

    -- EOD reconciliation results (Module 3)
    CREATE TABLE IF NOT EXISTS reconciliation (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        store_id INTEGER NOT NULL,
        s_date TEXT NOT NULL,
        expected_sales TEXT NOT NULL,
        hub_reported_sales TEXT,
        expected_cash TEXT NOT NULL,
        counted_cash TEXT,
        cash_drops TEXT NOT NULL,
        status TEXT NOT NULL,        -- matched | mismatch | review
        discrepancy TEXT,
        reason TEXT,
        computed_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(store_id, s_date),
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    -- Outgoing price change requests (Module 4) written to inbox/
    CREATE TABLE IF NOT EXISTS price_change_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        change_id VARCHAR(100) UNIQUE,
        store_id INTEGER NOT NULL,
        item_code TEXT,
        variant_code TEXT,
        old_price TEXT,
        new_price TEXT,
        change_type TEXT DEFAULT 'single',   -- single | bulk
        reason TEXT,
        status TEXT DEFAULT 'Pending',        -- Pending | Applied | Rejected | Partial
        request_file TEXT,
        ack_file TEXT,
        error_message TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        processed_at TEXT,
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );

    -- Supplier invoices (Module 5A)
    CREATE TABLE IF NOT EXISTS invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_number TEXT,
        supplier TEXT,
        invoice_date TEXT,
        total_amount TEXT,
        currency TEXT DEFAULT 'USD',
        status TEXT DEFAULT 'pending_review', -- pending_review | reviewed | matched
        raw_text TEXT,
        matched_count INTEGER DEFAULT 0,
        flagged_count INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS invoice_lines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_id INTEGER NOT NULL REFERENCES invoices(id),
        line_no INTEGER,
        description TEXT,
        quantity TEXT,
        unit_cost TEXT,
        code_hint TEXT,
        matched_item_code TEXT,
        matched_variant TEXT,
        match_method TEXT,        -- exact | fuzzy | none
        confidence REAL,
        margin_pct TEXT,
        suggested_price TEXT,
        status TEXT DEFAULT 'pending', -- pending | matched | flagged
        FOREIGN KEY (invoice_id) REFERENCES invoices(id)
    );
    """)

    cursor.execute("SELECT COUNT(*) FROM stores;")
    if cursor.fetchone()[0] == 0:
        _load_master_data(cursor)

    conn.commit()
    conn.close()


def _load_master_data(cursor):
    """Load master data from data package CSV files"""

    # Create a mapping for store IDs (BL01 code -> numeric ID)
    store_id_map = {}

    # Load stores
    stores_path = DATA_PACKAGE_DIR / "master" / "stores.csv"
    if stores_path.exists():
        with open(stores_path, 'r') as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, start=1):
                store_code = row['store_id']
                name = row['store_name']
                address = f"{row.get('address', '')}, {row.get('city', '')}, {row.get('state', '')}"

                cursor.execute(
                    "INSERT INTO stores (id, name, location) VALUES (?, ?, ?)",
                    (i, name, address)
                )
                store_id_map[store_code] = i

    # Load staff - use staff_id from CSV directly (201-204 for BL01, 301-302 for BL02)
    staff_path = DATA_PACKAGE_DIR / "master" / "staff.csv"
    if staff_path.exists():
        with open(staff_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                store_code = row['store_id']
                staff_code = row['staff_id']

                cursor.execute(
                    "INSERT INTO staff (id, store_id, name, role) VALUES (?, ?, ?, ?)",
                    (staff_code, store_id_map.get(store_code), row['name'], row['role'])
                )

    # Load devices
    devices_path = DATA_PACKAGE_DIR / "master" / "devices.csv"
    if devices_path.exists():
        with open(devices_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                store_code = row['store_id']
                device_id = row['device_id']
                device_type = row['device_type'].lower()  # counter, selfcheckout
                display_name = row['display_name']

                cursor.execute(
                    "INSERT INTO devices (store_id, id, type, name) VALUES (?, ?, ?, ?)",
                    (store_id_map.get(store_code), device_id, device_type, display_name)
                )

    # Load business accounts
    biz_accounts_path = DATA_PACKAGE_DIR / "business_accounts.csv"
    if biz_accounts_path.exists():
        with open(biz_accounts_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                cursor.execute(
                    "INSERT INTO business_accounts (account_number, name, credit_limit) VALUES (?, ?, ?)",
                    (row['account_id'], row['business_name'], row['credit_limit'])
                )

    # Seed departments + sample items so TLOG line items and price changes
    # have valid targets (FKs: transaction_lines -> items, price_changes -> items)
    for dept_id, dept_name, tax_group in [
        (1, 'Grocery', 'T0'), (2, 'Dairy', 'T1'),
        (3, 'Beverage', 'T1'), (4, 'Snacks', 'T0'),
    ]:
        cursor.execute(
            "INSERT OR IGNORE INTO departments (id, name, tax_group) VALUES (?, ?, ?)",
            (dept_id, dept_name, tax_group))

    # Seed items with 'REG' variant codes (matching TLOG data; base items use code+variant)
    # ITM001 REG = Espresso (dept 1 - Grocery)
    # ITM004 REG = Bagel Cream Cheese (dept 1 - Grocery)
    # MIL001 REG = Milk 1L (dept 2 - Dairy)
    # DRK001 REG = Cola 355ml (dept 3 - Beverage)
    # 200000002084 REG = Base item for ACK E312 test (dept 1 - Grocery)
    for code, variant, desc, dept_id, price, tax_group in [
        ('ITM001', 'REG', 'Espresso', 1, '2.5000', 'T0'),
        ('ITM004', 'REG', 'Bagel Cream Cheese', 1, '1.9900', 'T0'),
        ('MIL001', 'REG', 'Milk 1L', 2, '2.4900', 'T2'),
        ('DRK001', 'REG', 'Cola 355ml', 3, '2.9900', 'T1'),
        ('200000002084', 'REG', 'Base Espresso', 1, '3.9900', 'T0'),
    ]:
        cursor.execute(
            "INSERT OR IGNORE INTO items (item_code, variant_code, description, department_id, price, tax_group)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (code, variant, desc, dept_id, price, tax_group))

    # Base item (variant '000') for E312 error test in ACK_BL01_CHG-20261008-0002.xml
    cursor.execute(
        "INSERT OR IGNORE INTO items (item_code, variant_code, description, department_id, price, tax_group)"
        " VALUES ('200000001025', '000', 'Base Espresso', 1, '2.1000', 'T0')")

    # Sample pending hub price changes (seeded so inbox receipts can update them)
    for change_id, item_code, variant, old_price, new_price, reason in [
        ('PC20261001-001', 'MIL001', 'REG', '2.49', '2.79', 'Supplier price increase'),
        ('PC20261001-002', 'DRK001', 'REG', '2.99', '3.49', 'Price update from hub'),
        ('PC20261001-003', '200000002084', 'REG', '3.99', '4.49', 'Promo bump'),  # APPLIED in ACK
    ]:
        cursor.execute(
            "INSERT INTO price_changes (change_id, item_code, variant_code, old_price, new_price, status, reason)"
            " VALUES (?, ?, ?, ?, ?, 'Pending', ?)",
            (change_id, item_code, variant, old_price, new_price, reason))


def reset_and_load_master_data():
    """Reset database to clean state and load only master data from data package"""
    conn = get_db()
    cursor = conn.cursor()

    # Clear tables in reverse FK order
    for table in ['business_account_activity', 'transaction_tenders', 'transaction_lines',
                   'transactions', 'shift_summaries', 'eod_summaries', 'price_changes',
                   'sales_targets', 'promotions', 'items', 'devices', 'staff',
                   'departments', 'stores', 'business_accounts']:
        cursor.execute(f"DELETE FROM {table}")

    # Clear imports and load fresh
    cursor.execute("DELETE FROM imports")

    # Clear and reload master data
    cursor.execute("DELETE FROM business_accounts")
    _load_master_data(cursor)

    conn.commit()
    conn.close()
    print("Master data loaded from data package into existing database")


if __name__ == '__main__':
    init_db()
    print("Database initialized successfully!")