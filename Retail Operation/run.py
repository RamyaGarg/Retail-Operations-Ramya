#!/usr/bin/env python3
"""
Retail Operations Hub - Run script

Single command: initializes the database and starts the site on ONE port.
The FastAPI backend also serves the self-contained frontend, so the whole
app (UI + API) is one origin - no CORS, no second server to break the link.

Usage:
    python run.py            # start everything on http://localhost:8000
"""
import os
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
BACKEND_DIR = PROJECT_ROOT / "backend"
PORT = int(os.environ.get("PORT", "8000"))


def init_database():
    """Run the database initialization script"""
    print("Initializing database...")
    db_script = BACKEND_DIR / "database" / "db.py"
    result = subprocess.run([sys.executable, str(db_script)], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Database init error: {result.stderr}")
        sys.exit(1)
    print(result.stdout.strip())


def main():
    init_database()

    print("\nStarting Retail Operations Hub...")
    print(f"  Site (UI + API): http://localhost:{PORT}")
    print(f"  API base:        http://localhost:{PORT}/api\n")
    print("Press Ctrl+C to stop.")
    print("")

    sys.path.insert(0, str(BACKEND_DIR))
    import uvicorn
    from app.__init__ import app
    try:
        uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == '__main__':
    main()