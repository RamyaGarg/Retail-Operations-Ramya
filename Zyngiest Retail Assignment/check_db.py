import sqlite3
c = sqlite3.connect('backend/retail.db')
print('Items count:', c.execute('SELECT COUNT(*) FROM items').fetchone()[0])
print('Zero/null cost:', c.execute('SELECT COUNT(*) FROM items WHERE cost IS NULL OR cost = \'\' OR cost = \'0\' OR cost = \'0.0\' OR cost = \'0.00\'').fetchone()[0])
print('--- departments ---')
for row in c.execute('SELECT * FROM departments'):
    print(row)
print('--- items sample ---')
for row in c.execute('SELECT item_code, description, price, cost, department_id FROM items LIMIT 10'):
    print(row)
print('--- transaction_lines schema ---')
print(c.execute('PRAGMA table_info(transaction_lines)').fetchall())
