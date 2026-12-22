import sys
sys.path.insert(0, 'backend')
from database.db import init_db
init_db()
print('Database initialized successfully')