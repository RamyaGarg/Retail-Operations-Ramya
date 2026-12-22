import sqlite3
import os
import csv
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, 'retail.db')
DATA_PACKAGE_DIR = Path(__file__).parent.parent.parent / 'data_package_extracted' / 'data_package'

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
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
    CREATE TABLE IF NOT EXISTS imports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename VARCHAR(255) UNIQUE NOT NULL,
        format VARCHAR(20),
        processed_at TEXT DEFAULT CURRENT_TIMESTAMP,
        status VARCHAR(20),
        reason TEXT,
        accepted_count INTEGER DEFAULT 0,
        skipped_count INTEGER DEFAULT 0,
        flagged_count INTEGER DEFAULT 0
    );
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
    CREATE TABLE IF NOT EXISTS price_changes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        change_id VARCHAR(100) UNIQUE,
        item_code TEXT,
        variant_code TEXT,
        old_price TEXT,
        new_price TEXT,
        status VARCHAR(20),
        reason TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        processed_at TEXT,
        FOREIGN KEY (item_code, variant_code) REFERENCES items(item_code, variant_code)
    );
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
    CREATE TABLE IF NOT EXISTS staff_shifts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        staff_id TEXT NOT NULL,
        store_id INTEGER NOT NULL,
        shift_date TEXT NOT NULL,
        hours_worked TEXT NOT NULL DEFAULT '0.00',
        FOREIGN KEY (staff_id) REFERENCES staff(id),
        FOREIGN KEY (store_id) REFERENCES stores(id)
    );
    """)

    cursor.execute("SELECT COUNT(*) FROM stores;")
    if cursor.fetchone()[0] == 0:
        print('Loading master data from data package...')

        store_id_map = {}
        stores_path = DATA_PACKAGE_DIR / "master" / "stores.csv"
        if stores_path.exists():
            with open(stores_path, 'r') as f:
                reader = csv.DictReader(f)
                for i, row in enumerate(reader, start=1):
                    store_code = row['store_id']
                    name = row.get('store_name', store_code)
                    cursor.execute(
                        "INSERT INTO stores (id, name, location) VALUES (?, ?, ?)",
                        (i, name, row.get('store_id', ''))
                    )
                    store_id_map[store_code] = i
            print(f"  Loaded stores: {list(store_id_map.keys())}")

        staff_path = DATA_PACKAGE_DIR / "master" / "staff.csv"
        if staff_path.exists():
            with open(staff_path, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    store_code = row['store_id']
                    cursor.execute(
                        "INSERT INTO staff (id, store_id, name, role) VALUES (?, ?, ?, ?)",
                        (row['staff_id'], store_id_map.get(store_code), row['name'], row['role'])
                    )
            print(f"  Loaded staff")

        devices_path = DATA_PACKAGE_DIR / "master" / "devices.csv"
        if devices_path.exists():
            with open(devices_path, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    cursor.execute(
                        "INSERT INTO devices (store_id, id, type, name) VALUES (?, ?, ?, ?)",
                        (store_id_map.get(row['store_id']), row['device_id'], row['device_type'].lower(), row.get('display_name', ''))
                    )
            print(f"  Loaded devices")

        biz_path = DATA_PACKAGE_DIR / "business_accounts.csv"
        if biz_path.exists():
            with open(biz_path, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    cursor.execute(
                        "INSERT INTO business_accounts (account_number, name, credit_limit) VALUES (?, ?, ?)",
                        (row['account_id'], row['business_name'], row['credit_limit'])
                    )
            print(f"  Loaded business accounts")

        # Seed departments + sample items so FKs to items are valid
        for dept_id, dept_name, tax_group in [(1, 'Grocery', 'T0'), (2, 'Dairy', 'T1'), (3, 'Beverage', 'T1'), (4, 'Snacks', 'T0')]:
            cursor.execute(
                "INSERT OR IGNORE INTO departments (id, name, tax_group) VALUES (?, ?, ?)",
                (dept_id, dept_name, tax_group))

        for code, variant, desc, dept_id, price, tax_group in [
            ('ITM001', '000', 'Granola Bars 10ct', 4, '2.5000', 'T0'),
            ('ITM004', '000', 'Bottled Water 500ml', 3, '1.9900', 'T0'),
            ('MIL001', '000', 'Milk 1L', 2, '2.4900', 'T1'),
            ('DRK001', '000', 'Cola 355ml', 3, '2.9900', 'T1'),
        ]:
            cursor.execute(
                "INSERT OR IGNORE INTO items (item_code, variant_code, description, department_id, price, tax_group) VALUES (?, ?, ?, ?, ?, ?)",
                (code, variant, desc, dept_id, price, tax_group))
        print(f"  Seeded {cursor.execute('SELECT COUNT(*) FROM items').fetchone()[0]} items + departments")

    conn.commit()
    conn.close()
    print("Database initialized successfully!")

if __name__ == '__main__':
    init_db()