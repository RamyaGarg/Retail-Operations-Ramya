import pytest
import asyncio
import httpx
import time
import subprocess
import os
from playwright.sync_api import sync_playwright

BASE_URL = "http://localhost:8000"

@pytest.fixture(scope="module", autouse=True)
def server():
    """Ensure server is running or start it."""
    try:
        response = httpx.get(f"{BASE_URL}/health")
        if response.status_code == 200:
            yield
            return
    except httpx.RequestError:
        pass

    # Start server
    proc = subprocess.Popen(
        ["python", "-m", "backend.main"],
        env={**os.environ, "PORT": "8000"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )
    time.sleep(2) # Wait for start
    yield
    proc.terminate()

def test_health_endpoint():
    with httpx.Client() as client:
        response = client.get(f"{BASE_URL}/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"

def test_browser_lifecycle():
    with httpx.Client(timeout=60.0) as client:
        # 1. Start browser
        start_payload = {
            "url": "https://example.com/",
            "browser": "chrome",
            "headless": True
        }
        response = client.post(f"{BASE_URL}/start", json=start_payload)
        assert response.status_code == 200
        data = response.json()
        session_id = data["session_id"]
        assert data["status"] == "running"
        assert "pid" in data

        # Wait a bit longer for navigation and use a loop
        data_url = "about:blank"
        for _ in range(10):
            response = client.get(f"{BASE_URL}/geturl?session_id={session_id}")
            assert response.status_code == 200
            data = response.json()
            data_url = data["url"]
            if "example.com" in data_url:
                break
            time.sleep(1)

        assert "example.com" in data_url

        # 3. List sessions
        response = client.get(f"{BASE_URL}/sessions")
        assert response.status_code == 200
        sessions = response.json()["sessions"]
        assert any(s["session_id"] == session_id for s in sessions)

        # 4. Stop browser
        response = client.post(f"{BASE_URL}/stop", json={"session_id": session_id})
        assert response.status_code == 200
        assert response.json()["status"] == "stopped"

        # 5. Cleanup session
        response = client.post(f"{BASE_URL}/cleanup", json={"session_id": session_id})
        assert response.status_code == 200
        assert response.json()["status"] == "cleaned"

        # 6. Verify session is gone from list
        response = client.get(f"{BASE_URL}/sessions")
        assert not any(s["session_id"] == session_id for s in response.json()["sessions"])

def test_frontend_ui_flow():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(BASE_URL)

        # Check title
        assert "Stateless Browser Control" in page.title()

        # Fill form
        page.fill("#target-url", "https://example.org/")
        page.select_option("#browser-select", "chrome")

        # Click Launch
        page.click("button:has-text('Launch Browser')")

        # Wait for session to appear in table
        page.wait_for_selector("#sessions-table-body tr:not(:has-text('No browser sessions active'))")

        # Check if session ID is displayed
        session_id_cell = page.query_selector("#sessions-table-body td:first-child")
        session_id = session_id_cell.inner_text()
        assert len(session_id) > 0

        # Wait for "running" status
        page.wait_for_selector(f"tr[data-session-id='{session_id}'] span:has-text('RUNNING')")

        # Click Get URL button
        page.click(f"button.get-url-btn[data-session-id='{session_id}']")

        # Wait for URL result to appear
        page.wait_for_selector("#url-result:not(.hidden)")
        url_text = page.inner_text("#url-display")
        assert "example.org" in url_text

        # Click Stop
        page.click(f"button.stop-btn[data-session-id='{session_id}']")
        page.wait_for_selector(f"tr[data-session-id='{session_id}'] span:has-text('STOPPED')")

        # Click Cleanup
        page.click(f"button.cleanup-btn[data-session-id='{session_id}']")

        # Verify row is gone
        page.wait_for_selector("#sessions-table-body tr:has-text('No browser sessions active')")

        browser.close()
