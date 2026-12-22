import sqlite3
import os

db_path = os.path.join(os.path.dirname(__file__), 'backend', 'retail.db')
print(f"Checking DB at: {db_path}")
print(f"Exists: {os.path.exists(db_path)}")

conn = sqlite3.connect(db_path)
cursor = conn.cursor()
cursor.execute('SELECT COUNT(*) FROM stores')
count = cursor.fetchone()[0]
print('Stores count:', count)
conn.close()