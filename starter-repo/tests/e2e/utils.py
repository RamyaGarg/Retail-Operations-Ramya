"""
E2E Test Utilities - Patterns from e2e-inc/e2e + Playwright best practices

Provides:
- Deterministic assertions paired with actions (e2e pattern)
- Test data management with cleanup
- Flaky test prevention: retries, waits, stable selectors
- Multi-tab / multi-context helpers
- SSE connection testing utilities
- Visual regression helpers
- CI-aware skipping and conditional tests
"""

import os
import asyncio
import time
from contextlib import asynccontextmanager
from typing import Any, Callable, Optional
from dataclasses import dataclass
from pathlib import Path

from playwright.async_api import Page, BrowserContext, Browser, Locator, expect

# ============================================================================
# CI Detection & Configuration
# ============================================================================

IS_CI = os.environ.get("CI", "false").lower() == "true"
IS_GITHUB_ACTIONS = os.environ.get("GITHUB_ACTIONS", "false").lower() == "true"

# Timeouts (longer in CI)
DEFAULT_TIMEOUT = 30000 if IS_CI else 10000
ACTION_TIMEOUT = 10000 if IS_CI else 5000
NAVIGATION_TIMEOUT = 20000 if IS_CI else 10000

# Retry config
MAX_RETRIES = 3 if IS_CI else 1
RETRY_DELAY = 1000  # ms


# ============================================================================
# Test Data Management (with automatic cleanup)
# ============================================================================

@dataclass
class TestData:
    """Container for test data with automatic cleanup tracking"""
    created_ids: list[str] = None
    created_resources: list[dict] = None

    def __post_init__(self):
        self.created_ids = self.created_ids or []
        self.created_resources = self.created_resources or []

    def track_id(self, id: str):
        self.created_ids.append(id)

    def track_resource(self, type: str, id: str, data: dict = None):
        self.created_resources.append({"type": type, "id": id, "data": data or {}})

    async def cleanup(self, page: Page, api_base: str = "/api"):
        """Clean up created resources via API"""
        for resource in self.created_resources:
            try:
                await page.request.delete(f"{api_base}/{resource['type']}/{resource['id']}")
            except Exception:
                pass  # Best effort cleanup


# ============================================================================
# Stable Selector Helpers (e2e pattern: precise locators)
# ============================================================================

class Selectors:
    """Centralized, stable selectors - single source of truth"""

    # Navigation
    NAV = "nav, [role=navigation]"
    HEADER = "header, [role=banner]"
    MAIN = "main, [role=main]"
    FOOTER = "footer, [role=contentinfo]"

    # Forms
    FORM = "form"
    INPUT = "input:not([type=hidden]), textarea, select"
    BUTTON = "button, [role=button]"
    SUBMIT = 'button[type=submit], input[type=submit]'
    LABEL = "label"

    # Status/Feedback
    TOAST = "[role=status], [role=alert], .toast, .notification"
    LOADING = "[aria-busy=true], .loading, .spinner"
    ERROR = "[role=alert], .error, .alert-error"
    SUCCESS = ".success, .alert-success"

    # Tables/Lists
    TABLE = "table, [role=table]"
    ROW = "tr, [role=row]"
    CELL = "td, [role=cell], th, [role=columnheader]"

    # SSE/Real-time
    SSE_CONNECTED = "[data-sse-status=connected]"
    SSE_DISCONNECTED = "[data-sse-status=disconnected]"
    EVENT_LOG = "[data-event-log], .event-log"

    @classmethod
    def by_test_id(cls, test_id: str) -> str:
        """data-testid selector (most stable)"""
        return f"[data-testid={test_id}]"

    @classmethod
    def by_role(cls, role: str, name: str = None) -> str:
        """ARIA role selector (accessible + stable)"""
        if name:
            return f"[role={role}][name={name}]"
        return f"[role={role}]"

    @classmethod
    def by_label(cls, label: str) -> str:
        """Label-associated input"""
        return f"[aria-label={label}], label:has-text('{label}') + input, label:has-text('{label}') select, label:has-text('{label}') textarea"


# ============================================================================
# Action + Assertion Pairing (e2e pattern: deterministic check after each action)
# ============================================================================

class ActionAssert:
    """
    Pair every action with a deterministic assertion.
    Pattern from e2e-inc/e2e: agent.act() + expect() + agent.assert()
    Here: action() + expect() for pure Playwright.
    """

    def __init__(self, page: Page):
        self.page = page

    async def click_and_expect(self, locator: Locator, expectation: Callable, **kwargs):
        """Click then verify expectation"""
        await locator.click(**kwargs)
        await expectation()

    async def fill_and_expect(self, locator: Locator, value: str, expectation: Callable, **kwargs):
        """Fill then verify expectation"""
        await locator.fill(value, **kwargs)
        await expectation()

    async def navigate_and_expect(self, url: str, expectation: Callable, **kwargs):
        """Navigate then verify expectation"""
        await self.page.goto(url, **kwargs)
        await expectation()

    async def submit_form_and_expect(self, form: Locator, expectation: Callable, **kwargs):
        """Submit form then verify expectation"""
        await form.locator(Selectors.SUBMIT).first.click(**kwargs)
        await expectation()

    async def wait_for_sse_event(self, event_type: str, timeout: int = DEFAULT_TIMEOUT):
        """Wait for specific SSE event in event log"""
        await expect(self.page.locator(f"{Selectors.EVENT_LOG} >> text={event_type}")).to_be_visible(timeout=timeout)


# ============================================================================
# Flaky Test Prevention
# ============================================================================

async def wait_for_stable(locator: Locator, timeout: int = DEFAULT_TIMEOUT) -> Locator:
    """Wait for element to be stable (not animating, not moving)"""
    await locator.wait_for(state="stable", timeout=timeout)
    return locator


async def wait_for_network_idle(page: Page, timeout: int = DEFAULT_TIMEOUT):
    """Wait for network to be idle (no pending requests)"""
    await page.wait_for_load_state("networkidle", timeout=timeout)


async def retry_action(
    action: Callable,
    max_retries: int = MAX_RETRIES,
    delay: int = RETRY_DELAY,
    exceptions: tuple = (Exception,)
) -> Any:
    """Retry an async action with exponential backoff"""
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            return await action()
        except exceptions as e:
            last_error = e
            if attempt < max_retries:
                await asyncio.sleep(delay * (2 ** attempt) / 1000)
    raise last_error


async def wait_for_condition(
    condition: Callable[[], bool],
    timeout: int = DEFAULT_TIMEOUT,
    interval: int = 100
) -> bool:
    """Wait for a condition to become true"""
    start = time.time() * 1000
    while time.time() * 1000 - start < timeout:
        if await condition():
            return True
        await asyncio.sleep(interval / 1000)
    return False


# ============================================================================
# Multi-Tab / Multi-Context Helpers
# ============================================================================

@asynccontextmanager
async def new_tab(context: BrowserContext, url: str = None):
    """Create a new tab with automatic cleanup"""
    page = await context.new_page()
    try:
        if url:
            await page.goto(url, wait_until="domcontentloaded")
        yield page
    finally:
        await page.close()


@asynccontextmanager
async def new_context(browser: Browser, **kwargs):
    """Create a new browser context with automatic cleanup"""
    context = await browser.new_context(**kwargs)
    try:
        yield context
    finally:
        await context.close()


async def sync_tabs(page1: Page, page2: Page, selector: str, timeout: int = DEFAULT_TIMEOUT):
    """Wait for two tabs to show same content (multi-tab sync verification)"""
    await expect(page1.locator(selector)).to_be_visible(timeout=timeout)
    await expect(page2.locator(selector)).to_be_visible(timeout=timeout)
    content1 = await page1.locator(selector).inner_text()
    content2 = await page2.locator(selector).inner_text()
    assert content1 == content2, f"Tabs out of sync: '{content1}' != '{content2}'"


# ============================================================================
# SSE Testing Utilities
# ============================================================================

class SSETestHelper:
    """Utilities for testing Server-Sent Events"""

    def __init__(self, page: Page):
        self.page = page
        self.events_received = []

    async def connect(self, url: str = "/events"):
        """Connect to SSE endpoint via fetch (for programmatic testing)"""
        # For browser-based SSE testing, we check the UI event log
        pass

    async def wait_for_event(self, event_type: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
        """Wait for specific event type in the event log"""
        event_locator = self.page.locator(f"{Selectors.EVENT_LOG} >> text={event_type}")
        await expect(event_locator).to_be_visible(timeout=timeout)
        # Parse event data from log entry
        log_entry = event_locator.locator("..")  # Parent element
        text = await log_entry.inner_text()
        return {"type": event_type, "raw": text}

    async def wait_for_connection_status(self, status: str, timeout: int = DEFAULT_TIMEOUT):
        """Wait for SSE connection status (connected/disconnected/reconnecting)"""
        status_locator = self.page.locator(f"[data-sse-status={status}]")
        await expect(status_locator).to_be_visible(timeout=timeout)

    async def count_events(self, event_type: str = None) -> int:
        """Count events in log (total or by type)"""
        if event_type:
            return await self.page.locator(f"{Selectors.EVENT_LOG} >> text={event_type}").count()
        return await self.page.locator(f"{Selectors.EVENT_LOG} > *").count()

    async def clear_log(self):
        """Clear event log via UI button"""
        clear_btn = self.page.locator(Selectors.by_test_id("clear-logs"))
        if await clear_btn.count() > 0:
            await clear_btn.click()


# ============================================================================
# Visual Regression (snapshot testing)
# ============================================================================

async def assert_screenshot(page: Page, name: str, threshold: float = 0.1):
    """
    Visual regression test.
    Requires: playwright test --update-snapshots to create baseline.
    """
    await expect(page).to_have_screenshot(f"{name}.png", threshold=threshold)


async def assert_element_screenshot(locator: Locator, name: str, threshold: float = 0.1):
    """Visual regression on specific element"""
    await expect(locator).to_have_screenshot(f"{name}.png", threshold=threshold)


# ============================================================================
# Conditional Test Skipping (e2e pattern: skip when deps unavailable)
# ============================================================================

def skip_if_no_env(var: str, reason: str = None):
    """Decorator to skip test if env var not set"""
    import pytest
    return pytest.mark.skipif(
        not os.environ.get(var),
        reason=reason or f"Requires {var} environment variable"
    )


def skip_in_ci(reason: str = "Flaky in CI"):
    """Decorator to skip test in CI"""
    import pytest
    return pytest.mark.skipif(IS_CI, reason=reason)


def skip_if_no_browser(browser: str):
    """Decorator to skip if specific browser not available"""
    import pytest
    return pytest.mark.skipif(
        browser not in os.environ.get("PLAYWRIGHT_BROWSERS", "chromium"),
        reason=f"Requires {browser} browser"
    )


def only_in_ci(reason: str = "CI-only test"):
    """Decorator to run only in CI"""
    import pytest
    return pytest.mark.skipif(not IS_CI, reason=reason)


# ============================================================================
# Test Fixtures (pytest-style)
# ============================================================================

# These can be used with pytest fixtures or directly in tests

async def authenticated_page(context: BrowserContext, base_url: str, credentials: dict = None) -> Page:
    """Create page and authenticate if credentials provided"""
    page = await context.new_page()
    if credentials:
        await page.goto(f"{base_url}/login")
        await page.fill(Selectors.by_label("email"), credentials["email"])
        await page.fill(Selectors.by_label("password"), credentials["password"])
        await page.click(Selectors.SUBMIT)
        await wait_for_network_idle(page)
    return page


async def api_request(page: Page, method: str, path: str, data: dict = None, headers: dict = None):
    """Make API request with automatic auth header if available"""
    default_headers = {"Content-Type": "application/json"}
    if headers:
        default_headers.update(headers)
    return await page.request.fetch(
        path,
        method=method,
        data=data,
        headers=default_headers
    )


# ============================================================================
# Debugging Helpers
# ============================================================================

async def debug_page(page: Page, message: str = "Debug pause"):
    """Pause test execution for manual debugging (headed mode)"""
    if not IS_CI:
        print(f"\n[DEBUG] {message}")
        print(f"URL: {page.url}")
        await page.pause()


async def log_console(page: Page):
    """Log browser console messages"""
    page.on("console", lambda msg: print(f"[CONSOLE] {msg.type}: {msg.text}"))
    page.on("pageerror", lambda err: print(f"[PAGE ERROR] {err}"))


async def log_requests(page: Page):
    """Log network requests"""
    page.on("request", lambda req: print(f"[REQUEST] {req.method} {req.url}"))
    page.on("response", lambda res: print(f"[RESPONSE] {res.status} {res.url}"))


# ============================================================================
# Performance Timing
# ============================================================================

@dataclass
class TimingResult:
    name: str
    duration_ms: float
    success: bool

async def measure_time(name: str, action: Callable) -> TimingResult:
    """Measure execution time of an async action"""
    start = time.perf_counter()
    success = True
    try:
        await action()
    except Exception:
        success = False
        raise
    finally:
        duration = (time.perf_counter() - start) * 1000
        return TimingResult(name=name, duration_ms=duration, success=success)


# ============================================================================
# Test Report Helpers
# ============================================================================

def add_test_info(page: Page, key: str, value: str):
    """Add custom info to test report (shows in HTML report)"""
    # This works with pytest-playwright's metadata
    if hasattr(page, "_test_info"):
        page._test_info[key] = value


async def attach_screenshot(page: Page, name: str):
    """Attach screenshot to test report"""
    screenshot = await page.screenshot()
    # In pytest-playwright, this attaches automatically on failure
    # For manual attachment, use pytest's attachment mechanism
    return screenshot


# ============================================================================
# Example Usage Patterns
# ============================================================================

"""
# Example test using these utilities:

async def test_user_can_submit_form(page: Page, context: BrowserContext):
    # Setup
    action_assert = ActionAssert(page)
    sse_helper = SSETestHelper(page)
    test_data = TestData()

    # Navigate + verify
    await action_assert.navigate_and_expect(
        "/",
        lambda: expect(page.locator(Selectors.MAIN)).to_be_visible()
    )

    # Fill form + verify
    await action_assert.fill_and_expect(
        page.locator(Selectors.by_label("Name")),
        "Test User",
        lambda: expect(page.locator(Selectors.by_label("Name"))).to_have_value("Test User")
    )

    # Submit + verify SSE event
    await action_assert.submit_form_and_expect(
        page.locator(Selectors.FORM),
        lambda: sse_helper.wait_for_event("job_created")
    )

    # Verify SSE connection
    await sse_helper.wait_for_connection_status("connected")

    # Multi-tab sync test
    async with new_tab(context, page.url) as page2:
        await sync_tabs(page, page2, Selectors.TABLE)

    # Cleanup
    await test_data.cleanup(page)
"""


# ============================================================================
# Export all utilities
# ============================================================================

__all__ = [
    # Config
    "IS_CI", "IS_GITHUB_ACTIONS", "DEFAULT_TIMEOUT", "ACTION_TIMEOUT", "NAVIGATION_TIMEOUT",
    "MAX_RETRIES", "RETRY_DELAY",

    # Data
    "TestData",

    # Selectors
    "Selectors",

    # Action + Assert
    "ActionAssert",

    # Flaky prevention
    "wait_for_stable", "wait_for_network_idle", "retry_action", "wait_for_condition",

    # Multi-tab
    "new_tab", "new_context", "sync_tabs",

    # SSE
    "SSETestHelper",

    # Visual
    "assert_screenshot", "assert_element_screenshot",

    # Skipping
    "skip_if_no_env", "skip_in_ci", "skip_if_no_browser", "only_in_ci",

    # Fixtures
    "authenticated_page", "api_request",

    # Debug
    "debug_page", "log_console", "log_requests",

    # Timing
    "measure_time", "TimingResult",

    # Report
    "add_test_info", "attach_screenshot",
]