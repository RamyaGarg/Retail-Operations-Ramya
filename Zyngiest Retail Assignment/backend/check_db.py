import sqlite3
c = sqlite3.connect('retail.db')
print('Items count:', c.execute('SELECT COUNT(*) FROM items').fetchone()[0])
print('Cost null/empty count:', c.execute("SELECT COUNT(*) FROM items WHERE cost IS NULL OR cost='' OR cost='0' OR cost='0.0' OR cost='0.00'").fetchone()[0])
print('Departments:', c.execute('SELECT * FROM departments').fetchall())
print('Items sample:', c.execute('SELECT item_code, description, price, cost, department_id FROM items LIMIT 5').fetchall())