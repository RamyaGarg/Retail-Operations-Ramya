import sys
import os
sys.path.insert(0, 'C:/claudepro/Zyngiest Retail Assignment/backend/app/connectors')
from router import OUTBOX_DIR, process_price_list
from pathlib import Path
import asyncio
from database.db import get_db
from datetime import datetime

async def main():
    # Import both price lists
    for filename in ['PRICELIST_BL01.xml', 'PRICELIST_BL02.xml']:
        filepath = OUTBOX_DIR / filename
        if filepath.exists():
            print(f"Importing {filename}...")
            result = process_price_list(filename, filepath, [], [])
            print(f"Result: {result.dict()}")
        else:
            print(f"{filename} not found in {OUTBOX_DIR}")

if __name__ == '__main__':
    asyncio.run(main())