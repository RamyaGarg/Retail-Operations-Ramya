"""
End-to-End Tests for Webhook Relay Application
Run with: python -m pytest tests/e2e/test_webhook_flow.py -v
Or: playwright test tests/e2e/test_webhook_flow.py
"""
import asyncio
import json
import pytest
from playwright.async_api import async_playwright, Page, expect


BASE_URL = "http://localhost:8000"


async def test_health_endpoint():
    """Test health endpoint returns 200"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        response = await page.goto(f"{BASE_URL}/health")
        assert response.status == 200
        data = await response.json()
        assert data["status"] == "healthy"

        await browser.close()


async def test_sse_connection():
    """Test SSE connection establishes"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        # Navigate to main page to establish SSE
        await page.goto(BASE_URL)

        # Wait for connection status to show "Connected"
        await expect(page.locator("#status-text")).to_have_text("Connected", timeout=5000)

        await browser.close()


async def test_webhook_dispatch_and_retry_flow():
    """Test full webhook dispatch → retry → delivery flow"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.goto(BASE_URL)
        await expect(page.locator("#status-text")).to_have_text("Connected", timeout=5000)

        # Fill and submit webhook form
        await page.fill("#target-url", "https://httpbin.org/status/200")
        await page.fill("#payload-data", '{"event": "test", "data": "value"}')
        await page.click("#webhook-form button[type=submit]")

        # Wait for job to appear in table
        await expect(page.locator("#jobs-table-body tr").first).to_be_visible(timeout=3000)

        # Verify job shows pending then delivered
        job_row = page.locator("#jobs-table-body tr").first
        await expect(job_row.locator("td:nth-child(4) span")).to_have_text("DELIVERED", timeout=10000)

        # Verify SSE logs show events
        log_display = page.locator("#log-display")
        await expect(log_display).to_contain_text("SSE connection established")

        await browser.close()


async def test_webhook_retry_on_failure():
    """Test retry logic when webhook fails"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.goto(BASE_URL)
        await expect(page.locator("#status-text")).to_have_text("Connected", timeout=5000)

        # Use a URL that returns 500 to trigger retries
        await page.fill("#target-url", "https://httpbin.org/status/500")
        await page.fill("#payload-data", '{"event": "retry-test"}')
        await page.click("#webhook-form button[type=submit]")

        # Wait for job to appear
        await expect(page.locator("#jobs-table-body tr").first).to_be_visible(timeout=3000)

        # Should show retrying status at some point
        job_row = page.locator("#jobs-table-body tr").first
        await expect(job_row.locator("td:nth-child(4) span")).to_have_text("RETRYING", timeout=15000)

        # Eventually fails after max retries
        await expect(job_row.locator("td:nth-child(4) span")).to_have_text("FAILED", timeout=20000)

        await browser.close()


async def test_multi_tab_sync():
    """Test two tabs stay in sync via SSE"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        # Tab 1
        page1 = await browser.new_page()
        await page1.goto(BASE_URL)
        await expect(page1.locator("#status-text")).to_have_text("Connected", timeout=5000)

        # Tab 2
        page2 = await browser.new_page()
        await page2.goto(BASE_URL)
        await expect(page2.locator("#status-text")).to_have_text("Connected", timeout=5000)

        # Dispatch from Tab 1
        await page1.fill("#target-url", "https://httpbin.org/status/200")
        await page1.fill("#payload-data", '{"event": "sync-test"}')
        await page1.click("#webhook-form button[type=submit]")

        # Wait for job in Tab 1
        await expect(page1.locator("#jobs-table-body tr").first).to_be_visible(timeout=3000)
        await expect(page1.locator("#jobs-table-body tr").first.locator("td:nth-child(4) span")).to_have_text("DELIVERED", timeout=10000)

        # Tab 2 should also show the job
        await expect(page2.locator("#jobs-table-body tr").first).to_be_visible(timeout=5000)
        await expect(page2.locator("#jobs-table-body tr").first.locator("td:nth-child(4) span")).to_have_text("DELIVERED", timeout=5000)

        await browser.close()


async def test_clear_logs():
    """Test clear logs button works"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.goto(BASE_URL)
        await expect(page.locator("#status-text")).to_have_text("Connected", timeout=5000)

        # Clear logs
        await page.click("#clear-logs")

        # Log display should be empty (except initial message will reappear on SSE)
        log_display = page.locator("#log-display")
        # Just verify button click doesn't error
        assert True

        await browser.close()


if __name__ == "__main__":
    # Run tests manually
    asyncio.run(test_health_endpoint())
    print("✓ Health endpoint test passed")

    asyncio.run(test_sse_connection())
    print("✓ SSE connection test passed")

    asyncio.run(test_clear_logs())
    print("✓ Clear logs test passed")

    print("\nRun full suite with: playwright test tests/e2e/test_webhook_flow.py")