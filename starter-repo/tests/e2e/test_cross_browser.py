"""
Cross-Browser / Multi-Device E2E Tests
Parametrized tests that run on multiple browsers and devices via BrowserStack.
Run with: playwright test tests/e2e/test_cross_browser.py
Or: pytest tests/e2e/test_cross_browser.py -v
"""

import os
import pytest
from playwright.async_api import Page, expect

# Import utilities
import sys
sys.path.insert(0, os.path.dirname(__file__))
from utils import (
    IS_CI, DEFAULT_TIMEOUT, ActionAssert, SSETestHelper, TestData,
    Selectors, wait_for_network_idle, sync_tabs,
    skip_if_no_env, skip_in_ci,
)

# mobile_only and desktop_only are pytest fixtures from conftest.py

BASE_URL = os.environ.get("PLAYWRIGHT_BASE_URL", "http://localhost:8000")


# ============================================================================
# Test Helpers
# ============================================================================

async def setup_page(page: Page) -> tuple[ActionAssert, SSETestHelper, TestData]:
    """Common setup"""
    action_assert = ActionAssert(page)
    sse_helper = SSETestHelper(page)
    test_data = TestData()

    await page.goto(BASE_URL, wait_until="domcontentloaded")
    await wait_for_network_idle(page)
    await page.wait_for_selector(Selectors.SSE_CONNECTED, timeout=DEFAULT_TIMEOUT)

    return action_assert, sse_helper, test_data


async def submit_webhook(page: Page, action_assert: ActionAssert, target_url: str, payload: str):
    """Submit webhook form"""
    await action_assert.fill_and_expect(
        page.locator(Selectors.by_test_id("target-url")),
        target_url,
        lambda: expect(page.locator(Selectors.by_test_id("target-url"))).to_have_value(target_url)
    )

    await action_assert.fill_and_expect(
        page.locator(Selectors.by_test_id("payload-data")),
        payload,
        lambda: expect(page.locator(Selectors.by_test_id("payload-data"))).to_have_value(payload)
    )

    form = page.locator(Selectors.by_test_id("webhook-form"))
    await action_assert.submit_form_and_expect(
        form,
        lambda: expect(page.locator(Selectors.by_test_id("jobs-table-body") + " tr").first).to_be_visible(timeout=5000)
    )

    return page.locator(Selectors.by_test_id("jobs-table-body") + " tr").first


# ============================================================================
# Core Functionality Tests (Run on All Browsers)
# ============================================================================

async def test_health_endpoint_all_browsers(bs_page_param: Page, caps: dict):
    """Health endpoint works on all browsers"""
    response = await bs_page_param.goto(f"{BASE_URL}/health")
    assert response.status == 200
    data = await response.json()
    assert data["status"] == "healthy"


async def test_sse_connection_all_browsers(bs_page_param: Page, caps: dict):
    """SSE connection establishes on all browsers"""
    await bs_page_param.wait_for_selector(Selectors.SSE_CONNECTED, timeout=DEFAULT_TIMEOUT)
    await expect(bs_page_param.locator(Selectors.EVENT_LOG)).to_contain_text("SSE connection established")


async def test_form_submission_all_browsers(bs_page_param: Page, caps: dict):
    """Webhook form submits correctly on all browsers"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    job_row = await submit_webhook(
        bs_page_param, action_assert,
        "https://httpbin.org/status/200",
        '{"event": "cross-browser-test"}'
    )

    status_cell = job_row.locator(Selectors.by_test_id("job-status"))
    await expect(status_cell).to_have_text("DELIVERED", timeout=15000)

    await sse_helper.wait_for_event("job_created")
    await sse_helper.wait_for_event("job_delivered")


async def test_clear_logs_all_browsers(bs_page_param: Page, caps: dict):
    """Clear logs button works on all browsers"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    clear_btn = bs_page_param.locator(Selectors.by_test_id("clear-logs"))
    await clear_btn.click()
    await expect(clear_btn).to_be_enabled()


async def test_form_validation_all_browsers(bs_page_param: Page, caps: dict):
    """Form validation prevents empty submission on all browsers"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    form = bs_page_param.locator(Selectors.by_test_id("webhook-form"))
    submit_btn = form.locator(Selectors.SUBMIT)
    await submit_btn.click()

    await expect(bs_page_param.locator(Selectors.ERROR).first).to_be_visible(timeout=3000)


# ============================================================================
# Desktop-Specific Tests
# ============================================================================

async def test_multi_tab_sync_desktop(bs_page_param: Page, bs_context, caps: dict, desktop_only):
    """Multi-tab sync works on desktop browsers"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Open second tab in same context
    page2 = await bs_context.new_page()
    await page2.goto(BASE_URL, wait_until="domcontentloaded")
    await wait_for_network_idle(page2)
    await page2.wait_for_selector(Selectors.SSE_CONNECTED, timeout=DEFAULT_TIMEOUT)

    try:
        # Dispatch from Tab 1
        job_row = await submit_webhook(
            bs_page_param, action_assert,
            "https://httpbin.org/status/200",
            '{"event": "sync-test"}'
        )

        # Wait for delivery in Tab 1
        status_cell_1 = job_row.locator(Selectors.by_test_id("job-status"))
        await expect(status_cell_1).to_have_text("DELIVERED", timeout=15000)

        # Tab 2 should also show the job
        job_row_2 = page2.locator(Selectors.by_test_id("jobs-table-body") + " tr").first
        await expect(job_row_2).to_be_visible(timeout=5000)

        status_cell_2 = job_row_2.locator(Selectors.by_test_id("job-status"))
        await expect(status_cell_2).to_have_text("DELIVERED", timeout=5000)

        # Verify content matches
        content_1 = await job_row.inner_text()
        content_2 = await job_row_2.inner_text()
        assert content_1 == content_2, f"Tabs out of sync: '{content_1}' != '{content_2}'"
    finally:
        await page2.close()


async def test_keyboard_navigation_desktop(bs_page_param: Page, caps: dict, desktop_only):
    """Keyboard navigation works on desktop"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Tab through form
    await bs_page_param.keyboard.press("Tab")  # target-url
    await bs_page_param.keyboard.press("Tab")  # payload-data
    await bs_page_param.keyboard.press("Tab")  # submit-btn

    # Verify focus
    submit_btn = bs_page_param.locator(Selectors.by_test_id("submit-btn"))
    await expect(submit_btn).to_be_focused()


async def test_hover_states_desktop(bs_page_param: Page, caps: dict, desktop_only):
    """Hover states work on desktop"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Hover over submit button
    submit_btn = bs_page_param.locator(Selectors.by_test_id("submit-btn"))
    await submit_btn.hover()

    # Check for hover styles (button should be interactive)
    await expect(submit_btn).to_be_enabled()


# ============================================================================
# Mobile-Specific Tests
# ============================================================================

async def test_touch_interaction_mobile(bs_page_param: Page, caps: dict, mobile_only):
    """Touch interactions work on mobile"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Tap target URL field
    target_url = bs_page_param.locator(Selectors.by_test_id("target-url"))
    await target_url.tap()
    await expect(target_url).to_be_focused()

    # Fill via tap + virtual keyboard simulation
    await target_url.fill("https://httpbin.org/status/200")
    await expect(target_url).to_have_value("https://httpbin.org/status/200")


async def test_viewport_responsive_mobile(bs_page_param: Page, caps: dict, mobile_only):
    """UI adapts to mobile viewport"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Check viewport
    viewport = bs_page_param.viewport_size
    assert viewport is not None
    assert viewport["width"] <= 768  # Mobile breakpoint

    # Form should be stacked/vertical on mobile
    form = bs_page_param.locator(Selectors.by_test_id("webhook-form"))
    await expect(form).to_be_visible()


async def test_scroll_behavior_mobile(bs_page_param: Page, caps: dict, mobile_only):
    """Scrolling works on mobile"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Scroll to bottom
    await bs_page_param.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    await bs_page_param.wait_for_timeout(500)

    # SSE console should be visible
    sse_console = bs_page_param.locator(Selectors.by_test_id("sse-console"))
    await expect(sse_console).to_be_in_viewport()


# ============================================================================
# Visual Regression Tests (All Browsers)
# ============================================================================

async def test_dashboard_snapshot_all_browsers(bs_page_param: Page, caps: dict):
    """Visual regression: dashboard initial state"""
    from utils import assert_screenshot
    await setup_page(bs_page_param)
    browser_name = caps.get("browserName", "chromium")
    device_name = caps.get("bstack:options", {}).get("deviceName", "desktop")
    await assert_screenshot(bs_page_param, f"dashboard-initial-{browser_name}-{device_name}")


async def test_dashboard_with_job_snapshot_all_browsers(bs_page_param: Page, caps: dict):
    """Visual regression: dashboard with delivered job"""
    from utils import assert_screenshot
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    await submit_webhook(
        bs_page_param, action_assert,
        "https://httpbin.org/status/200",
        '{"event": "snapshot-test"}'
    )

    job_row = bs_page_param.locator(Selectors.by_test_id("jobs-table-body") + " tr").first
    await expect(job_row.locator(Selectors.by_test_id("job-status"))).to_have_text("DELIVERED", timeout=15000)

    browser_name = caps.get("browserName", "chromium")
    device_name = caps.get("bstack:options", {}).get("deviceName", "desktop")
    await assert_screenshot(bs_page_param, f"dashboard-with-job-{browser_name}-{device_name}")


# ============================================================================
# Performance Tests (All Browsers)
# ============================================================================

async def test_page_load_performance(bs_page_param: Page, caps: dict):
    """Page loads within acceptable time"""
    from utils import measure_time

    result = await measure_time("page-load", lambda: bs_page_param.goto(BASE_URL, wait_until="networkidle"))

    # Should load within 5 seconds (10s in CI)
    max_time = 10000 if IS_CI else 5000
    assert result.duration_ms < max_time, f"Page load took {result.duration_ms}ms (max {max_time}ms)"


async def test_sse_connection_time(bs_page_param: Page, caps: dict):
    """SSE connects within acceptable time"""
    from utils import measure_time

    result = await measure_time("sse-connect", lambda: bs_page_param.wait_for_selector(Selectors.SSE_CONNECTED, timeout=DEFAULT_TIMEOUT))

    assert result.duration_ms < 5000, f"SSE connection took {result.duration_ms}ms"


# ============================================================================
# Accessibility Tests (All Browsers)
# ============================================================================

async def test_form_accessibility(bs_page_param: Page, caps: dict):
    """Form has proper accessibility attributes"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Check labels
    target_url = bs_page_param.locator(Selectors.by_test_id("target-url"))
    payload_data = bs_page_param.locator(Selectors.by_test_id("payload-data"))

    # Should have aria-label or associated label
    target_label = await target_url.get_attribute("aria-label") or await target_url.get_attribute("placeholder")
    payload_label = await payload_data.get_attribute("aria-label") or await payload_data.get_attribute("placeholder")

    assert target_label, "Target URL field missing accessible label"
    assert payload_label, "Payload field missing accessible label"

    # Submit button should be accessible
    submit_btn = bs_page_param.locator(Selectors.by_test_id("submit-btn"))
    await expect(submit_btn).to_be_enabled()
    btn_text = await submit_btn.inner_text()
    assert btn_text.strip(), "Submit button missing text"


async def test_table_accessibility(bs_page_param: Page, caps: dict):
    """Jobs table has proper accessibility"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Add a job first
    await submit_webhook(
        bs_page_param, action_assert,
        "https://httpbin.org/status/200",
        '{"event": "a11y-test"}'
    )

    # Table should have proper role
    table = bs_page_param.locator(Selectors.by_test_id("jobs-table-body"))
    await expect(table).to_be_visible()

    # Rows should be accessible
    rows = table.locator(Selectors.by_test_id("job-row"))
    count = await rows.count()
    assert count > 0, "No job rows found"


# ============================================================================
# BrowserStack-Specific Tests
# ============================================================================

async def test_browserstack_session_id(bs_page_param: Page, caps: dict, skip_if_local):
    """BrowserStack session ID is available"""
    from browserstack.reporters import get_browserstack_session_id
    session_id = await get_browserstack_session_id(bs_page_param)
    assert session_id, "BrowserStack session ID not found"
    assert len(session_id) > 10, f"Invalid session ID: {session_id}"


async def test_browserstack_artifacts(bs_page_param: Page, caps: dict, bs_artifact_collector, skip_if_local):
    """BrowserStack artifacts are collectible"""
    from browserstack.reporters import get_browserstack_session_id

    session_id = await get_browserstack_session_id(bs_page_param)
    if not session_id:
        pytest.skip("No session ID")

    artifacts = await bs_artifact_collector.collect_all(session_id)
    assert artifacts["video_url"], "Video URL not available"
    print(f"Video URL: {artifacts['video_url']}")


# ============================================================================
# Edge Case Tests
# ============================================================================

async def test_special_characters_in_payload(bs_page_param: Page, caps: dict):
    """Handle special characters in payload"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    special_payload = '{"message": "Hello \\n\\t\\r \\" \\\\ \\u0041 \\u{1F600}"}'

    job_row = await submit_webhook(
        bs_page_param, action_assert,
        "https://httpbin.org/status/200",
        special_payload
    )

    status_cell = job_row.locator(Selectors.by_test_id("job-status"))
    await expect(status_cell).to_have_text("DELIVERED", timeout=15000)


async def test_large_payload(bs_page_param: Page, caps: dict):
    """Handle large payload"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    large_payload = '{"data": "' + "x" * 10000 + '"}'

    job_row = await submit_webhook(
        bs_page_param, action_assert,
        "https://httpbin.org/status/200",
        large_payload
    )

    status_cell = job_row.locator(Selectors.by_test_id("job-status"))
    await expect(status_cell).to_have_text("DELIVERED", timeout=15000)


async def test_rapid_submissions(bs_page_param: Page, caps: dict):
    """Handle rapid form submissions"""
    action_assert, sse_helper, test_data = await setup_page(bs_page_param)

    # Submit 3 jobs rapidly
    for i in range(3):
        await submit_webhook(
            bs_page_param, action_assert,
            "https://httpbin.org/status/200",
            f'{{"event": "rapid-{i}"}}'
        )

    # All should be delivered
    rows = bs_page_param.locator(Selectors.by_test_id("jobs-table-body") + " tr")
    count = await rows.count()
    assert count >= 3, f"Expected at least 3 jobs, got {count}"

    for i in range(count):
        row = rows.nth(i)
        status = row.locator(Selectors.by_test_id("job-status"))
        await expect(status).to_have_text("DELIVERED", timeout=15000)


# ============================================================================
# Local-only Tests (when not on BrowserStack)
# ============================================================================

async def test_local_network_mocking(page: Page, skip_if_not_local):
    """Test network mocking works locally"""
    from browserstack.mocks import NetworkMocker, CommonMocks

    mocker = CommonMocks.mock_httpbin(page)
    await mocker.start()

    try:
        response = await page.request.get("https://httpbin.org/get")
        assert response.status == 200
        data = await response.json()
        assert data["origin"] == "127.0.0.1"
    finally:
        await mocker.stop()


async def test_local_recording(page: Page, skip_if_not_local):
    """Test network recording works locally"""
    from browserstack.mocks import record_network

    recorder = await record_network(page, "test-recordings.json")

    await page.goto("https://httpbin.org/get")
    await page.wait_for_load_state("networkidle")

    await recorder.stop()
    recorder.save("test-recordings.json")

    import json
    recordings = json.loads(open("test-recordings.json").read())
    assert len(recordings) > 0

    import os
    os.remove("test-recordings.json")