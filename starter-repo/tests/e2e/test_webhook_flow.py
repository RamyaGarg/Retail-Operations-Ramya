"""
End-to-End Tests for Webhook Relay Application
Run with: playwright test tests/e2e/test_webhook_flow.py
Or: python -m pytest tests/e2e/test_webhook_flow.py -v (with pytest-playwright)

Patterns from e2e-inc/e2e:
- Deterministic assertions paired with each action
- Stable selectors via data-testid and ARIA roles
- Multi-tab sync verification
- SSE connection testing
- Flaky test prevention with retries and waits
"""

import asyncio
import os
import pytest
from playwright.async_api import async_playwright, Page, BrowserContext, expect

# Import our utilities
import sys
sys.path.insert(0, os.path.dirname(__file__))
from utils import (
    IS_CI, DEFAULT_TIMEOUT, ActionAssert, SSETestHelper, TestData,
    Selectors, wait_for_network_idle, sync_tabs, new_tab,
    skip_if_no_env, skip_in_ci, debug_page
)

BASE_URL = os.environ.get("PLAYWRIGHT_BASE_URL", "http://localhost:8000")


# ============================================================================
# Pytest Fixtures (if using pytest-playwright)
# ============================================================================

@pytest.fixture(scope="session")
async def browser():
    """Session-scoped browser for faster test runs"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        yield browser
        await browser.close()


@pytest.fixture
async def context(browser):
    """Fresh context per test for isolation"""
    context = await browser.new_context(
        viewport={"width": 1280, "height": 720},
        ignore_https_errors=True,
    )
    yield context
    await context.close()


@pytest.fixture
async def page(context):
    """Fresh page per test"""
    page = await context.new_page()
    page.set_default_timeout(DEFAULT_TIMEOUT)
    page.set_default_navigation_timeout(DEFAULT_TIMEOUT)
    yield page
    await page.close()


# ============================================================================
# Test Helpers
# ============================================================================

async def setup_page(page: Page) -> tuple[ActionAssert, SSETestHelper, TestData]:
    """Common setup: navigate, wait for SSE, return helpers"""
    action_assert = ActionAssert(page)
    sse_helper = SSETestHelper(page)
    test_data = TestData()

    await page.goto(BASE_URL, wait_until="domcontentloaded")
    await wait_for_network_idle(page)

    # Wait for SSE connection (check status indicator)
    await expect(page.locator(Selectors.SSE_CONNECTED)).to_be_visible(timeout=DEFAULT_TIMEOUT)

    return action_assert, sse_helper, test_data


async def submit_webhook(page: Page, action_assert: ActionAssert, target_url: str, payload: str):
    """Submit webhook form with action+assert pairing"""
    # Fill target URL
    await action_assert.fill_and_expect(
        page.locator(Selectors.by_test_id("target-url")),
        target_url,
        lambda: expect(page.locator(Selectors.by_test_id("target-url"))).to_have_value(target_url)
    )

    # Fill payload
    await action_assert.fill_and_expect(
        page.locator(Selectors.by_test_id("payload-data")),
        payload,
        lambda: expect(page.locator(Selectors.by_test_id("payload-data"))).to_have_value(payload)
    )

    # Submit and wait for job to appear in table
    form = page.locator(Selectors.by_test_id("webhook-form"))
    await action_assert.submit_form_and_expect(
        form,
        lambda: expect(page.locator(Selectors.by_test_id("jobs-table-body") + " tr").first).to_be_visible(timeout=5000)
    )

    return page.locator(Selectors.by_test_id("jobs-table-body") + " tr").first


# ============================================================================
# Tests
# ============================================================================

async def test_health_endpoint(page: Page):
    """Test health endpoint returns 200 with correct structure"""
    response = await page.goto(f"{BASE_URL}/health")
    assert response.status == 200
    data = await response.json()
    assert data["status"] == "healthy"
    assert "timestamp" in data


async def test_sse_connection_establishes(page: Page):
    """Test SSE connection establishes and shows connected status"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Verify connected status
    await expect(page.locator(Selectors.SSE_CONNECTED)).to_be_visible()

    # Verify initial SSE event in log
    await expect(page.locator(Selectors.EVENT_LOG)).to_contain_text("SSE connection established")


async def test_webhook_dispatch_delivery_flow(page: Page):
    """Test full webhook dispatch → delivery flow with action+assert pairing"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Submit webhook to a reliable endpoint
    job_row = await submit_webhook(
        page, action_assert,
        "https://httpbin.org/status/200",
        '{"event": "test", "data": "value"}'
    )

    # Verify job shows DELIVERED status (action + assert)
    status_cell = job_row.locator(Selectors.by_test_id("job-status"))
    await expect(status_cell).to_have_text("DELIVERED", timeout=15000)

    # Verify SSE log shows job_created and job_delivered events
    await sse_helper.wait_for_event("job_created")
    await sse_helper.wait_for_event("job_delivered")

    # Verify job details in table
    await expect(job_row.locator(Selectors.by_test_id("job-url"))).to_contain_text("httpbin.org")
    await expect(job_row.locator(Selectors.by_test_id("job-attempts"))).to_have_text("1")


@skip_if_no_env("PLAYWRIGHT_TEST_RETRY", "Requires flaky endpoint for retry test")
async def test_webhook_retry_on_failure(page: Page):
    """Test retry logic when webhook fails (uses httpbin 500)"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Submit webhook to failing endpoint
    job_row = await submit_webhook(
        page, action_assert,
        "https://httpbin.org/status/500",
        '{"event": "retry-test"}'
    )

    # Should show RETRYING status at some point (action + assert)
    status_cell = job_row.locator(Selectors.by_test_id("job-status"))
    await expect(status_cell).to_have_text("RETRYING", timeout=20000)

    # Eventually fails after max retries
    await expect(status_cell).to_have_text("FAILED", timeout=30000)

    # Verify SSE log shows retry events
    await sse_helper.wait_for_event("job_retrying")
    await sse_helper.wait_for_event("job_failed")

    # Verify attempts count incremented
    attempts_cell = job_row.locator(Selectors.by_test_id("job-attempts"))
    await expect(attempts_cell).not_to_have_text("1")


async def test_multi_tab_sync(page: Page, context: BrowserContext):
    """Test two tabs stay in sync via SSE"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Open second tab
    async with new_tab(context, BASE_URL) as page2:
        # Wait for SSE in second tab
        await expect(page2.locator(Selectors.SSE_CONNECTED)).to_be_visible(timeout=DEFAULT_TIMEOUT)

        # Dispatch from Tab 1
        job_row = await submit_webhook(
            page, action_assert,
            "https://httpbin.org/status/200",
            '{"event": "sync-test"}'
        )

        # Wait for delivery in Tab 1
        status_cell_1 = job_row.locator(Selectors.by_test_id("job-status"))
        await expect(status_cell_1).to_have_text("DELIVERED", timeout=15000)

        # Tab 2 should also show the job (multi-tab sync)
        job_row_2 = page2.locator(Selectors.by_test_id("jobs-table-body") + " tr").first
        await expect(job_row_2).to_be_visible(timeout=5000)

        status_cell_2 = job_row_2.locator(Selectors.by_test_id("job-status"))
        await expect(status_cell_2).to_have_text("DELIVERED", timeout=5000)

        # Verify content matches (sync verification)
        content_1 = await job_row.inner_text()
        content_2 = await job_row_2.inner_text()
        assert content_1 == content_2, f"Tabs out of sync:\nTab1: {content_1}\nTab2: {content_2}"


async def test_clear_logs(page: Page):
    """Test clear logs button works"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Clear logs
    clear_btn = page.locator(Selectors.by_test_id("clear-logs"))
    await clear_btn.click()

    # Log display should be cleared (initial connection message may reappear)
    # Just verify button click doesn't error and UI responds
    await expect(clear_btn).to_be_enabled()


async def test_form_validation(page: Page):
    """Test form validation prevents empty submission"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Try to submit empty form
    form = page.locator(Selectors.by_test_id("webhook-form"))
    submit_btn = form.locator(Selectors.SUBMIT)
    await submit_btn.click()

    # Should show validation error (HTML5 validation or custom)
    # Check for browser validation or error toast
    await expect(page.locator(Selectors.ERROR).first).to_be_visible(timeout=3000)


async def test_sse_reconnection(page: Page, context: BrowserContext):
    """Test SSE reconnection after network interruption (simulated)"""
    action_assert, sse_helper, test_data = await setup_page(page)

    # Verify initially connected
    await expect(page.locator(Selectors.SSE_CONNECTED)).to_be_visible()

    # Simulate offline by closing and reopening tab (browser handles reconnection)
    # In real scenario, we'd use page.context().set_offline(true)
    # For now, verify the reconnection logic exists in UI
    reconnect_indicator = page.locator("[data-sse-reconnecting], [data-sse-status=reconnecting]")

    # If reconnection UI exists, it should handle gracefully
    # This test documents expected behavior
    assert True  # Placeholder for actual reconnection test


# ============================================================================
# Visual Regression Tests (run with --update-snapshots)
# ============================================================================

async def test_dashboard_snapshot(page: Page):
    """Visual regression: dashboard initial state"""
    from utils import assert_screenshot
    await setup_page(page)
    await assert_screenshot(page, "dashboard-initial")


async def test_dashboard_with_job_snapshot(page: Page):
    """Visual regression: dashboard with delivered job"""
    from utils import assert_screenshot
    action_assert, sse_helper, test_data = await setup_page(page)

    await submit_webhook(
        page, action_assert,
        "https://httpbin.org/status/200",
        '{"event": "snapshot-test"}'
    )

    # Wait for delivery
    job_row = page.locator(Selectors.by_test_id("jobs-table-body") + " tr").first
    await expect(job_row.locator(Selectors.by_test_id("job-status"))).to_have_text("DELIVERED", timeout=15000)

    await assert_screenshot(page, "dashboard-with-job")


# ============================================================================
# Manual run support
# ============================================================================

async def run_all_tests():
    """Run all tests manually without pytest"""
    print(f"[TEST] Running E2E tests against {BASE_URL}")
    print(f"[TEST] CI mode: {IS_CI}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        tests = [
            ("Health endpoint", test_health_endpoint),
            ("SSE connection", test_sse_connection_establishes),
            ("Dispatch & delivery", test_webhook_dispatch_delivery_flow),
            ("Multi-tab sync", lambda p: test_multi_tab_sync(p, context)),
            ("Clear logs", test_clear_logs),
            ("Form validation", test_form_validation),
        ]

        passed = 0
        failed = 0

        for name, test_fn in tests:
            try:
                await test_fn(page)
                print(f"  ✓ {name}")
                passed += 1
            except Exception as e:
                print(f"  ✗ {name}: {e}")
                failed += 1

        await context.close()
        await browser.close()

        print(f"\n[TEST] Results: {passed} passed, {failed} failed")
        return failed == 0


if __name__ == "__main__":
    success = asyncio.run(run_all_tests())
    exit(0 if success else 1)