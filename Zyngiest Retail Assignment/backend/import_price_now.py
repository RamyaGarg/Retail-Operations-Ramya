import sys
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime
from decimal import Decimal

sys.path.insert(0, 'C:/claudepro/Zyngiest Retail Assignment/backend/app/connectors')
from router import OUTBOX_DIR, process_price_list

def parse_price_list_xml(filepath):
    """Parse a PRICELIST XML file and extract departments and items"""
    tree = ET.parse(filepath)
    root = tree.getroot()

    departments = []
    items = []

    # Parse departments
    for dept_elem in root.find('Departments').findall('Department'):
        dept = {
            'code': dept_elem.get('code'),
            'name': dept_elem.get('name'),
            'tax_group': dept_elem.get('defaultTaxGroup'),
            'age_restriction': dept_elem.get('minAge'),
        }
        departments.append(dept)

    # Parse items
    for item_elem in root.find('Items').findall('Item'):
        item = {
            'item_code': item_elem.get('code'),
            'variant_code': item_elem.get('variant'),
            'description': item_elem.get('description'),
            'department_id': item_elem.get('dept'),
            'price': item_elem.get('price'),
            'tax_group': item_elem.get('taxGroup'),
            'age_restriction': item_elem.get('minAge'),
        }
        items.append(item)

    return departments, items

# Parse both price lists
for filename in ['PRICELIST_BL01.xml', 'PRICELIST_BL02.xml']:
    filepath = OUTBOX_DIR / filename
    if filepath.exists():
        print(f"Parsing {filename}...")
        departments, items = parse_price_list_xml(filepath)
        print(f"  Departments: {len(departments)}, Items: {len(items)}")

        # Upsert departments first, then items
        from database.db import get_db
        conn = get_db()
        cursor = conn.cursor()

        # Upsert departments
        for dept in departments:
            code = int(dept['code']) if dept['code'] else 0
            cursor.execute("""
                INSERT INTO departments (id, name, tax_group, age_restriction)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET name = excluded.name,
                    tax_group = excluded.tax_group,
                    age_restriction = excluded.age_restriction
            """, (code, dept['name'], dept['tax_group'], dept['age_restriction']))

        # Upsert items with cost = 60% of price
        for item in items:
            cost = str(float(item['price']) * 0.6)
            cursor.execute("""
                INSERT INTO items (item_code, variant_code, description, department_id, price,
                                   tax_group, age_restriction, cost)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_code, variant_code) DO UPDATE SET
                    description = excluded.description,
                    department_id = excluded.department_id,
                    price = excluded.price,
                    tax_group = excluded.tax_group,
                    age_restriction = excluded.age_restriction,
                    cost = excluded.cost
            """, (
                item['item_code'], item['variant_code'], item['description'],
                int(item['department_id']) if item['department_id'] else 0,
                str(item['price']), item['tax_group'], item['age_restriction'], cost,
            ))

        # Record import
        cursor.execute("""
            INSERT INTO imports (filename, format, status, processed_at, accepted_count, skipped_count, flagged_count)
            VALUES (?, 'pricelist', 'success', ?, ?, 0, 0)
        """, (filename, datetime.now().isoformat(), len(items)))

        conn.commit()
        conn.close()
        print(f"  {filename}: imported successfully")
    else:
        print(f"{filename} not found in {OUTBOX_DIR}")