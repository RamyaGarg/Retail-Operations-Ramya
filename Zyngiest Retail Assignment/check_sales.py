import sqlite3
from datetime import date, timedelta
from decimal import Decimal
c = sqlite3.connect('backend/retail.db')

print('--- distinct sale dates and daily totals ---')
rows = c.execute('''
    SELECT date(tx_timestamp) as sale_date,
           ROUND(SUM(CAST(total AS REAL)), 2) as sales,
           COUNT(*) as txns
    FROM transactions
    WHERE status = 'COMPLETE' AND is_cancelled = 0
    GROUP BY date(tx_timestamp)
    ORDER BY sale_date
''').fetchall()
for row in rows:
    print(row)

print('\n--- min/max dates ---')
print(c.execute('SELECT MIN(date(tx_timestamp)), MAX(date(tx_timestamp)) FROM transactions WHERE status = \'COMPLETE\' AND is_cancelled = 0').fetchone())

print('\n--- store ids present ---')
print(c.execute('SELECT store_id, COUNT(*) FROM transactions WHERE status = \'COMPLETE\' AND is_cancelled = 0 GROUP BY store_id').fetchall())

print('\n--- tx_timestamp samples ---')
for row in c.execute('SELECT tx_timestamp FROM transactions WHERE status = \'COMPLETE\' AND is_cancelled = 0 LIMIT 10'):
    print(row)

print('\n--- total transactions ---')
print(c.execute('SELECT COUNT(*) FROM transactions WHERE status = \'COMPLETE\' AND is_cancelled = 0').fetchone()[0])
