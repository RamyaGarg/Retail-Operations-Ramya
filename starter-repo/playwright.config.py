# Playwright configuration for E2E tests
# Run: playwright test tests/e2e/

import os

# Base URL for tests (can be overridden with PLAYWRIGHT_BASE_URL)
BASE_URL = os.environ.get("PLAYWRIGHT_BASE_URL", "http://localhost:8000")

config = {
    "testDir": "tests/e2e",
    "timeout": 30000,
    "expect": {"timeout": 10000},
    "fullyParallel": True,
    "retries": 1,
    "use": {
        "baseURL": BASE_URL,
        "trace": "on-first-retry",
        "headless": True,
    },
    "projects": [
        {"name": "chromium", "use": {"browserName": "chromium"}},
    ],
}