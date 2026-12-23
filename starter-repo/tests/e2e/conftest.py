"""
Pytest fixtures for BrowserStack E2E tests.
Provides: browser, context, page, bs_page, authenticated_page, api_request, test_data
"""

import os
import pytest
import asyncio
from typing import AsyncGenerator, Optional, Dict, Any
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

# Import our utilities
import sys
sys.path.insert(0, os.path.dirname(__file__))
from utils import (
    IS_CI, DEFAULT_TIMEOUT, ActionAssert, SSETestHelper, TestData,
    Selectors, wait_for_network_idle, new_tab, new_context,
    skip_if_no_env, skip_in_ci,
)

# Import BrowserStack modules
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'browserstack'))
from config import get_config, BrowserStackConfig
from capabilities import get_capabilities, get_playwright_projects
from local_tunnel import LocalTunnelManager, LocalTunnelConfig
from reporters import AllureReporter, JUnitReporter, BrowserStackArtifactCollector, get_browserstack_session_id


# ============================================================================
# Configuration
# ============================================================================

BASE_URL = os.environ.get("PLAYWRIGHT_BASE_URL", "http://localhost:8000")
BS_CONFIG = get_config()


# ============================================================================
# Session-scoped Fixtures
# ============================================================================

@pytest.fixture(scope="session")
def bs_config() -> BrowserStackConfig:
    """BrowserStack configuration"""
    return BS_CONFIG


@pytest.fixture(scope="session")
def browser_matrix() -> list:
    """Get browser capability matrix based on environment"""
    matrix = os.environ.get("BROWSERSTACK_MATRIX", "ci")
    return get_capabilities(matrix)


@pytest.fixture(scope="session")
async def local_tunnel(bs_config: BrowserStackConfig) -> AsyncGenerator[Optional[LocalTunnelManager], None]:
    """Start BrowserStack Local tunnel if configured (session-scoped)"""
    if not bs_config.local or not bs_config.is_configured():
        yield None
        return

    config = LocalTunnelConfig(
        access_key=bs_config.access_key,
        local_identifier=bs_config.local_identifier,
        verbose=True,
        force=True,
        only_automate=True,
    )
    manager = LocalTunnelManager(config)
    success = await manager.start(timeout=120)
    if not success:
        pytest.skip("Failed to start BrowserStack Local tunnel")

    yield manager
    manager.stop()


@pytest.fixture(scope="session")
async def playwright() -> AsyncGenerator[Playwright, None]:
    """Session-scoped Playwright instance"""
    async with async_playwright() as p:
        yield p


@pytest.fixture(scope="session")
async def browser(playwright: Playwright, bs_config: BrowserStackConfig, local_tunnel) -> AsyncGenerator[Browser, None]:
    """
    Session-scoped browser.
    - Local: launches chromium
    - BrowserStack: connects via CDP (first capability only for session browser)
    """
    if bs_config.is_configured() and bs_config.local:
        # For BrowserStack, we typically create new browser per test via connect
        # This fixture provides a local browser for setup/teardown
        browser = await playwright.chromium.launch(headless=True)
    else:
        browser = await playwright.chromium.launch(headless=True)

    yield browser
    await browser.close()


# ============================================================================
# Test-scoped Fixtures
# ============================================================================

@pytest.fixture
async def context(browser: Browser, bs_config: BrowserStackConfig, request) -> AsyncGenerator[BrowserContext, None]:
    """Fresh context per test with viewport and permissions"""
    # Get browser capability for this test (from parametrize or default)
    caps = getattr(request, "param", {}) if hasattr(request, "param") else {}

    context_options = {
        "viewport": {"width": 1280, "height": 720},
        "ignore_https_errors": True,
        "record_video_dir": "test-results/videos" if bs_config.is_configured() else None,
    }

    # Add BrowserStack options if in caps
    if caps.get("bstack:options"):
        context_options["bstack:options"] = caps["bstack:options"]

    ctx = await browser.new_context(**context_options)
    ctx.set_default_timeout(DEFAULT_TIMEOUT)
    ctx.set_default_navigation_timeout(DEFAULT_TIMEOUT)

    yield ctx
    await ctx.close()


@pytest.fixture
async def page(context: BrowserContext, bs_config: BrowserStackConfig) -> AsyncGenerator[Page, None]:
    """Fresh page per test with default timeouts"""
    pg = await context.new_page()
    pg.set_default_timeout(DEFAULT_TIMEOUT)
    pg.set_default_navigation_timeout(DEFAULT_TIMEOUT)

    # Enable console/error logging for debugging
    if not IS_CI:
        pg.on("console", lambda msg: print(f"[CONSOLE] {msg.type}: {msg.text}"))
        pg.on("pageerror", lambda err: print(f"[PAGE ERROR] {err}"))

    yield pg
    await pg.close()


@pytest.fixture
async def bs_page(page: Page, bs_config: BrowserStackConfig, request) -> AsyncGenerator[Page, None]:
    """
    BrowserStack-enhanced page.
    - Automatically navigates to base URL
    - Waits for network idle
    - Captures BrowserStack session ID
    - Attaches artifacts on failure
    """
    # Navigate to base URL
    await page.goto(bs_config.base_url, wait_until="domcontentloaded")
    await wait_for_network_idle(page)

    # Store session info for reporters
    session_id = await get_browserstack_session_id(page)
    if session_id:
        request.node.browserstack_session_id = session_id

    # Store browser/OS info for reporters
    if hasattr(request.node, "callspec"):
        caps = request.node.callspec.params.get("caps", {})
        bstack_opts = caps.get("bstack:options", {})
        request.node.browser_name = caps.get("browserName", "chromium")
        request.node.os_name = bstack_opts.get("os", "Windows")
        request.node.device_name = bstack_opts.get("deviceName", "")

    yield page

    # Artifact collection on failure (handled by pytest_runtest_makereport)
    pass


@pytest.fixture
def action_assert(page: Page) -> ActionAssert:
    """ActionAssert helper for action+assertion pairing"""
    return ActionAssert(page)


@pytest.fixture
def sse_helper(page: Page) -> SSETestHelper:
    """SSETestHelper for SSE connection testing"""
    return SSETestHelper(page)


@pytest.fixture
def test_data() -> TestData:
    """TestData container with automatic cleanup"""
    return TestData()


@pytest.fixture
async def setup_page(page: Page, action_assert: ActionAssert, sse_helper: SSETestHelper, test_data: TestData):
    """Common setup: returns (action_assert, sse_helper, test_data)"""
    # Wait for SSE connection
    await page.wait_for_selector(Selectors.SSE_CONNECTED, timeout=DEFAULT_TIMEOUT)
    return action_assert, sse_helper, test_data


# ============================================================================
# API Helper Fixtures
# ============================================================================

@pytest.fixture
def api_request(page: Page):
    """Make API requests with proper headers"""
    async def _request(method: str, path: str, data: dict = None, headers: dict = None):
        default_headers = {"Content-Type": "application/json"}
        if headers:
            default_headers.update(headers)
        return await page.request.fetch(
            f"{BASE_URL}{path}",
            method=method,
            data=data,
            headers=default_headers,
        )
    return _request


@pytest.fixture
async def authenticated_page(context: BrowserContext, bs_config: BrowserStackConfig) -> AsyncGenerator[Page, None]:
    """Page with authentication (if credentials provided)"""
    page = await context.new_page()
    credentials = {
        "email": os.environ.get("TEST_USER_EMAIL"),
        "password": os.environ.get("TEST_USER_PASSWORD"),
    }

    if credentials["email"] and credentials["password"]:
        await page.goto(f"{bs_config.base_url}/login")
        await page.fill(Selectors.by_label("email"), credentials["email"])
        await page.fill(Selectors.by_label("password"), credentials["password"])
        await page.click(Selectors.SUBMIT)
        await wait_for_network_idle(page)

    yield page
    await page.close()


# ============================================================================
# Multi-tab Fixtures
# ============================================================================

@pytest.fixture
async def second_tab(context: BrowserContext, bs_config: BrowserStackConfig) -> AsyncGenerator[Page, None]:
    """Second tab for multi-tab sync testing"""
    page = await context.new_page()
    await page.goto(bs_config.base_url, wait_until="domcontentloaded")
    await wait_for_network_idle(page)
    await page.wait_for_selector(Selectors.SSE_CONNECTED, timeout=DEFAULT_TIMEOUT)
    yield page
    await page.close()


# ============================================================================
# BrowserStack-specific Fixtures
# ============================================================================

@pytest.fixture
def bs_artifact_collector(bs_config: BrowserStackConfig) -> BrowserStackArtifactCollector:
    """BrowserStack artifact collector for session videos/logs"""
    return BrowserStackArtifactCollector(bs_config.username, bs_config.access_key)


@pytest.fixture
def allure_reporter() -> AllureReporter:
    """Allure reporter instance"""
    return AllureReporter()


@pytest.fixture
def junit_reporter() -> JUnitReporter:
    """JUnit reporter instance"""
    return JUnitReporter()


# ============================================================================
# Parametrized Cross-Browser Fixtures
# ============================================================================

def pytest_generate_tests(metafunc):
    """Parametrize tests with browser capabilities"""
    if "caps" in metafunc.fixturenames:
        matrix = os.environ.get("BROWSERSTACK_MATRIX", "ci")
        capabilities = get_capabilities(matrix)
        metafunc.parametrize("caps", capabilities, indirect=True)


@pytest.fixture
def caps(request) -> Dict[str, Any]:
    """Browser capability for current test (from parametrize)"""
    return request.param


@pytest.fixture
async def bs_browser(playwright: Playwright, caps: Dict[str, Any], bs_config: BrowserStackConfig, local_tunnel) -> AsyncGenerator[Browser, None]:
    """Browser connected to BrowserStack (or local) for specific capability"""
    if bs_config.is_configured() and "bstack:options" in caps:
        # Connect to BrowserStack via CDP
        cdp_url = bs_config.get_connect_url()
        browser = await playwright.chromium.connect_over_cdp(cdp_url)
    else:
        # Local browser
        browser_name = caps.get("browserName", "chromium")
        browser = await getattr(playwright, browser_name).launch(headless=True)

    yield browser
    await browser.close()


@pytest.fixture
async def bs_context(bs_browser: Browser, caps: Dict[str, Any]) -> AsyncGenerator[BrowserContext, None]:
    """Context with BrowserStack capability options"""
    ctx = await bs_browser.new_context(
        viewport={"width": 1280, "height": 720},
        ignore_https_errors=True,
        record_video_dir="test-results/videos",
    )
    yield ctx
    await ctx.close()


@pytest.fixture
async def bs_page_param(bs_context: BrowserContext, bs_config: BrowserStackConfig, caps: Dict[str, Any], request) -> AsyncGenerator[Page, None]:
    """Page for parametrized cross-browser test"""
    page = await bs_context.new_page()
    page.set_default_timeout(DEFAULT_TIMEOUT)

    await page.goto(bs_config.base_url, wait_until="domcontentloaded")
    await wait_for_network_idle(page)

    # Store session info
    session_id = await get_browserstack_session_id(page)
    if session_id:
        request.node.browserstack_session_id = session_id

    bstack_opts = caps.get("bstack:options", {})
    request.node.browser_name = caps.get("browserName", "chromium")
    request.node.os_name = bstack_opts.get("os", "Windows")
    request.node.device_name = bstack_opts.get("deviceName", "")

    yield page
    await page.close()


# ============================================================================
# Utility Fixtures
# ============================================================================

@pytest.fixture
def skip_if_local(request):
    """Skip test if running locally (not on BrowserStack)"""
    if not BS_CONFIG.is_configured():
        pytest.skip("Requires BrowserStack credentials")


@pytest.fixture
def skip_if_not_local(request):
    """Skip test if running on BrowserStack"""
    if BS_CONFIG.is_configured():
        pytest.skip("Local-only test")


@pytest.fixture
def mobile_only(request):
    """Skip if not mobile"""
    caps = getattr(request.node, "callspec", None)
    if caps:
        device = caps.params.get("caps", {}).get("bstack:options", {}).get("deviceName")
        if not device:
            pytest.skip("Mobile-only test")
    else:
        pytest.skip("Mobile-only test (no caps)")


@pytest.fixture
def desktop_only(request):
    """Skip if mobile"""
    caps = getattr(request.node, "callspec", None)
    if caps:
        device = caps.params.get("caps", {}).get("bstack:options", {}).get("deviceName")
        if device:
            pytest.skip("Desktop-only test")
    else:
        pytest.skip("Desktop-only test (no caps)")


# ============================================================================
# Cleanup Helpers
# ============================================================================

@pytest.fixture(autouse=True)
async def cleanup_test_data(page: Page, test_data: TestData):
    """Automatic cleanup of test data after each test"""
    yield
    await test_data.cleanup(page)


# ============================================================================
# Debug Fixtures
# ============================================================================

@pytest.fixture
def debug_page(page: Page):
    """Pause test for debugging (headed mode only)"""
    if not IS_CI:
        print(f"\n[DEBUG] Paused at {page.url}")
        page.pause()
    yield


# ============================================================================
# Export all fixtures
# ============================================================================

__all__ = [
    "bs_config", "browser_matrix", "local_tunnel", "playwright", "browser",
    "context", "page", "bs_page", "action_assert", "sse_helper", "test_data",
    "setup_page", "api_request", "authenticated_page", "second_tab",
    "bs_artifact_collector", "allure_reporter", "junit_reporter",
    "caps", "bs_browser", "bs_context", "bs_page_param",
    "skip_if_local", "skip_if_not_local", "mobile_only", "desktop_only",
    "cleanup_test_data", "debug_page",
]