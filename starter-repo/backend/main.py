import os
import asyncio
import time
import datetime
from typing import List, Dict, Optional
from fastapi import FastAPI, Request, Response, BackgroundTasks, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel

# Robust import for both direct run and module run
try:
    from backend.utils import sse_manager, retry_with_backoff, tail_file
except ImportError:
    from utils import sse_manager, retry_with_backoff, tail_file

app = FastAPI(title="75-Minute Machine Coding Starter")

# --- Middleware: Logging & Error Handling ---
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    try:
        response = await call_next(request)
        process_time = (time.time() - start_time) * 1000
        print(f"INFO: {request.method} {request.url.path} - {response.status_code} ({process_time:.2f}ms)")
        return response
    except Exception as e:
        print(f"ERROR: Unhandled exception on {request.url.path}: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": "Internal Server Error", "detail": str(e)},
        )

# --- Persistence ---
db = {
    "jobs": {},
    "items": [],
}

# --- Core API Routes ---

@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "timestamp": str(datetime.datetime.now()),
        "port": os.environ.get("PORT", "8000")
    }

@app.get("/events")
async def events_handler():
    """SSE endpoint for real-time UI updates."""
    return StreamingResponse(sse_manager.subscribe(), media_type="text/event-stream")

# --- Example of Bullet (ii): Async Job with Retry ---
async def simulated_webhook_task(job_id: str, target_url: str):
    async def attempt_post():
        print(f"Attempting delivery to {target_url} (Attempt {db['jobs'][job_id]['attempts']})...")
        if db["jobs"][job_id]["attempts"] < 2:
            db["jobs"][job_id]["attempts"] += 1
            await sse_manager.broadcast({"type": "job_update", "job_id": job_id, "attempts": db["jobs"][job_id]["attempts"], "status": "retrying", "url": target_url})
            raise Exception("Remote server timeout (500)")
        return "Success"

    try:
        await retry_with_backoff(attempt_post)
        db["jobs"][job_id]["status"] = "delivered"
        await sse_manager.broadcast({"type": "job_update", "job_id": job_id, "attempts": db["jobs"][job_id]["attempts"], "status": "delivered", "url": target_url})
    except Exception as e:
        db["jobs"][job_id]["status"] = "failed"
        await sse_manager.broadcast({"type": "job_update", "job_id": job_id, "attempts": db["jobs"][job_id]["attempts"], "status": "failed", "error": str(e), "url": target_url})

@app.post("/jobs")
async def create_job(target_url: str, background_tasks: BackgroundTasks):
    job_id = str(int(time.time() * 1000))[-6:]
    db["jobs"][job_id] = {"status": "pending", "attempts": 1, "url": target_url}
    background_tasks.add_task(simulated_webhook_task, job_id, target_url)
    return {"job_id": job_id, "status": "pending"}

# --- Static File Serving ---
if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/", response_class=HTMLResponse)
async def get_index():
    with open("static/index.html", "r") as f:
        return f.read()

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
