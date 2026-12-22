# Webhook Relay & Retry Inspector - Documentation

**Deployed URL**: Not yet deployed
**Generated**: 2026-12-22 16:40:12
**Repository**: RamyaGarg/Retail-Operations-Ramya

---

## 🎯 Overview

A real-time webhook delivery system with automatic retry logic, built for 75-minute machine coding interviews. Demonstrates:

- **FastAPI** backend with async background tasks
- **Server-Sent Events (SSE)** for real-time UI updates
- **Exponential backoff retry** for resilient webhook delivery
- **Vanilla JS + Tailwind CDN** frontend (zero build step)
- **Single-service deployment** (backend serves static assets)

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| **Webhook Dispatch** | Send HTTP POST requests to any URL with custom JSON payload |
| **Automatic Retry** | Exponential backoff (1s, 2s, 4s) up to 3 attempts |
| **Real-time Updates** | SSE stream shows job status changes instantly |
| **Live Job Table** | Track all dispatches: ID, target, attempts, status |
| **Event Log Console** | Raw SSE event stream for debugging |
| **Multi-tab Sync** | Open multiple tabs - all stay in sync via SSE |
| **Health Endpoint** | `/health` for load balancer checks |

---

## 🔌 API Endpoints

- `@app.middleware("http")`
- `@app.get("/health")`
- `@app.get("/events")`
- `@app.post("/jobs")`
- `@app.get("/", response_class=HTMLResponse)`


---

## 📡 SSE Event Types

| Event | Payload |
|-------|---------|
| `job_update` | `{"type": "job_update", "job_id": "abc123", "attempts": 1, "status": "pending|retrying|delivered|failed", "url": "..."}` |

---

## 🏗 Architecture

```
┌─────────────┐     REST POST      ┌─────────────┐     SSE      ┌─────────────┐
│   Browser   │ ──────────────────▶ │  FastAPI    │ ────────────▶ │   Browser   │
│  (Client)   │  /jobs (dispatch)  │  (Backend)  │  /events      │  (Client)   │
└─────────────┘                    └──────┬──────┘               └─────────────┘
                                          │
                              ┌───────────┴───────────┐
                              ▼                       ▼
                        ┌─────────────┐         ┌─────────────┐
                        │ In-Memory   │         │ Background  │
                        │ Job Store   │         │ Worker      │
                        │ (Dict)      │         │ (Retry)     │
                        └─────────────┘         └─────────────┘
```

---

## 🚀 Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Start server
python backend/main.py

# Open http://localhost:8000
```

---

## 🧪 Testing

```bash
# Manual verification (see scripts/test_commands.txt)
curl http://localhost:8000/health

# E2E Tests (Playwright)
playwright install
playwright test tests/e2e/test_webhook_flow.py
```

---

## 📦 Deployment

### Render
1. Connect GitHub repo to Render
2. Build Command: `pip install -r requirements.txt`
3. Start Command: `python backend/main.py`
4. Auto-deploys on push to `main`

### Railway
1. Connect GitHub repo to Railway
2. Auto-detects Python, uses `Procfile`
3. Auto-deploys on push to `main`

### Environment Variables
| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `8000` | Port to bind (auto-set by platform) |

---

## 📁 Project Structure

```
starter-repo/
├── backend/
│   ├── main.py          # FastAPI app
│   ├── utils.py         # SSEManager, retry_with_backoff, tail_file
│   └── models.py        # Pydantic models (if needed)
├── static/
│   └── index.html       # Tailwind + vanilla JS UI
├── tests/
│   └── e2e/             # Playwright E2E tests
├── scripts/
│   ├── test_commands.txt    # Manual curl tests
│   ├── code_review.py       # Code cleanup
│   └── deploy.py            # This script
├── CLAUDE.md            # 6-phase workflow
├── requirements.txt     # Python deps
├── Procfile             # Start command
└── README.md            # Quick start
```

---

## 🔧 Extending the Starter

### Add SQLite Persistence
```python
# backend/main.py
import sqlite3
conn = sqlite3.connect("jobs.db", check_same_thread=False)
```

### Add Authentication
```python
# middleware
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    token = request.headers.get("Authorization")
    # validate...
```

### Add More Endpoints
Follow the pattern in `main.py`:
```python
@app.get("/api/new-endpoint")
async def new_endpoint():
    return {"data": "value"}
```

---

## 📝 License

MIT - Use freely for interviews and learning.
