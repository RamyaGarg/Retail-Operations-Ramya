"""FastAPI main application for Retail Operations"""
import os
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

# Add backend to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

from app.connectors.router import router

# Project root (Retail Operation/) and the self-contained frontend dir
# backend/app/__init__.py -> backend/app -> backend -> Retail Operation
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

app = FastAPI(
    title="Retail Operations Hub API",
    description="In-store hub file exchange v2.1-r7 with dual format support (XML v2/JSON v3)",
    version="2.1.0",
)

# CORS (kept for any external tooling; the site itself is same-origin)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include router
app.include_router(router, prefix="/api")

# --- Single-origin site: serve the self-contained frontend at /  ---
@app.get("/", response_class=HTMLResponse)
async def index():
    p = FRONTEND_DIR / "index.html"
    if p.exists():
        return p.read_text(encoding="utf-8")
    return "<html><body><h1>Retail Operations Hub</h1><p>frontend/index.html not found.</p></body></html>"

# Serve any static assets next to index.html at /static/...
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

@app.get("/health")
async def health():
    return {"status": "healthy"}

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)