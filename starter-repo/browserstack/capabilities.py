"""
BrowserStack Capabilities Builder
Builds dynamic capabilities for cross-browser/device testing on BrowserStack.
"""

import os
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from playwright.async_api import BrowserType


@dataclass
class BSConfig:
    """BrowserStack configuration from environment"""
    username: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_USERNAME", ""))
    access_key: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_ACCESS_KEY", ""))
    hub_url: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_HUB_URL", "https://hub.browserstack.com/wd/hub"))
    build_name: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_BUILD_NAME", "local-build"))
    project_name: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_PROJECT_NAME", "starter-repo"))
    session_name: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_SESSION_NAME", "e2e-test"))
    local: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_LOCAL", "false").lower() == "true")
    local_identifier: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_LOCAL_IDENTIFIER", ""))
    debug: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_DEBUG", "true").lower() == "true")
    video: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_VIDEO", "true").lower() == "true")
    network_logs: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_NETWORK_LOGS", "true").lower() == "true")
    console_logs: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_CONSOLE_LOGS", "info"))
    appium_version: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_APPIUM_VERSION", "2.0.0"))
    idle_timeout: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_IDLE_TIMEOUT", "90")))
    max_duration: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_MAX_DURATION", "1800")))

    def is_configured(self) -> bool:
        return bool(self.username and self.access_key)


@dataclass
class BrowserCapability:
    """Single browser/device capability definition"""
    browser: str
    browser_version: str = "latest"
    os: str = "Windows"
    os_version: str = "11"
    device: Optional[str] = None
    real_mobile: bool = False
    name: str = ""

    def to_playwright_caps(self) -> Dict[str, Any]:
        """Convert to Playwright BrowserStack capabilities"""
        caps = {
            "browserName": self.browser.lower(),
            "browserVersion": self.browser_version,
            "bstack:options": {
                "os": self.os,
                "osVersion": self.os_version,
                "buildName": BSConfig().build_name,
                "projectName": BSConfig().project_name,
                "sessionName": self.name or f"{self.browser} {self.browser_version} on {self.os} {self.os_version}",
                "local": BSConfig().local,
                "debug": BSConfig().debug,
                "video": BSConfig().video,
                "networkLogs": BSConfig().network_logs,
                "consoleLogs": BSConfig().console_logs,
                "idleTimeout": BSConfig().idle_timeout,
                "maxDuration": BSConfig().max_duration,
            }
        }
        if self.local_identifier:
            caps["bstack:options"]["localIdentifier"] = self.local_identifier
        if self.device:
            caps["bstack:options"]["deviceName"] = self.device
            caps["bstack:options"]["realMobile"] = self.real_mobile
        return caps


# ============================================================================
# Pre-defined Capability Matrices
# ============================================================================

DESKTOP_BROWSERS: List[BrowserCapability] = [
    BrowserCapability(browser="chromium", browser_version="latest", os="Windows", os_version="11", name="Chrome Latest Win11"),
    BrowserCapability(browser="chromium", browser_version="latest-1", os="Windows", os_version="10", name="Chrome Prev Win10"),
    BrowserCapability(browser="firefox", browser_version="latest", os="Windows", os_version="11", name="Firefox Latest Win11"),
    BrowserCapability(browser="firefox", browser_version="latest-1", os="macOS", os_version="Ventura", name="Firefox Prev macOS"),
    BrowserCapability(browser="webkit", browser_version="latest", os="macOS", os_version="Sonoma", name="Safari Latest macOS"),
    BrowserCapability(browser="webkit", browser_version="latest-1", os="macOS", os_version="Ventura", name="Safari Prev macOS"),
    BrowserCapability(browser="chromium", browser_version="latest", os="OS X", os_version="Sonoma", name="Chrome Latest macOS"),
    BrowserCapability(browser="chromium", browser_version="latest", os="Linux", os_version="Ubuntu 22.04", name="Chrome Latest Linux"),
]

MOBILE_DEVICES: List[BrowserCapability] = [
    BrowserCapability(browser="chromium", device="Samsung Galaxy S23", real_mobile=True, name="Galaxy S23 Chrome"),
    BrowserCapability(browser="chromium", device="Samsung Galaxy S22", real_mobile=True, name="Galaxy S22 Chrome"),
    BrowserCapability(browser="webkit", device="iPhone 15", real_mobile=True, name="iPhone 15 Safari"),
    BrowserCapability(browser="webkit", device="iPhone 14", real_mobile=True, name="iPhone 14 Safari"),
    BrowserCapability(browser="webkit", device="iPhone 13", real_mobile=True, name="iPhone 13 Safari"),
    BrowserCapability(browser="chromium", device="Google Pixel 7", real_mobile=True, name="Pixel 7 Chrome"),
    BrowserCapability(browser="chromium", device="Google Pixel 6", real_mobile=True, name="Pixel 6 Chrome"),
    BrowserCapability(browser="webkit", device="iPad Pro 12.9 2022", real_mobile=True, name="iPad Pro Safari"),
]

EDGE_CASE_BROWSERS: List[BrowserCapability] = [
    BrowserCapability(browser="chromium", browser_version="119", os="Windows", os_version="11", name="Chrome 119 Win11"),
    BrowserCapability(browser="firefox", browser_version="118", os="Windows", os_version="10", name="Firefox 118 Win10"),
    BrowserCapability(browser="webkit", browser_version="17", os="macOS", os_version="Ventura", name="Safari 17 macOS"),
    BrowserCapability(browser="chromium", browser_version="latest", os="OS X", os_version="Monterey", name="Chrome Monterey"),
]

ALL_DESKTOP = DESKTOP_BROWSERS
ALL_MOBILE = MOBILE_DEVICES
ALL_BROWSERS = DESKTOP_BROWSERS + MOBILE_DEVICES
CI_BROWSERS = [DESKTOP_BROWSERS[0], DESKTOP_BROWSERS[2], DESKTOP_BROWSERS[4]]  # Chrome, Firefox, Safari latest
CI_MOBILE = [MOBILE_DEVICES[0], MOBILE_DEVICES[2]]  # Galaxy S23, iPhone 15


def get_capabilities(
    matrix: str = "ci",
    custom: List[BrowserCapability] = None
) -> List[Dict[str, Any]]:
    """
    Get capability list for a matrix.
    matrix: 'ci' | 'desktop' | 'mobile' | 'all' | 'edge'
    custom: Optional custom list of BrowserCapability
    """
    if custom:
        selected = custom
    elif matrix == "ci":
        selected = CI_BROWSERS + CI_MOBILE
    elif matrix == "desktop":
        selected = ALL_DESKTOP
    elif matrix == "mobile":
        selected = ALL_MOBILE
    elif matrix == "all":
        selected = ALL_BROWSERS
    elif matrix == "edge":
        selected = EDGE_CASE_BROWSERS
    else:
        selected = CI_BROWSERS

    config = BSConfig()
    if not config.is_configured():
        # Return Playwright local browser configs for local testing
        return [{"browserName": caps.browser.lower()} for caps in selected]

    return [caps.to_playwright_caps() for caps in selected]


def get_playwright_projects(matrix: str = "ci") -> List[Dict[str, Any]]:
    """Generate Playwright projects config for playwright.config.py"""
    caps_list = get_capabilities(matrix)
    projects = []
    for i, caps in enumerate(caps_list):
        name = caps.get("bstack:options", {}).get("sessionName", f"browser-{i}")
        project = {"name": name, "use": {}}
        if "browserName" in caps:
            project["use"]["browserName"] = caps["browserName"]
        if "browserVersion" in caps:
            project["use"]["browserVersion"] = caps["browserVersion"]
        if "bstack:options" in caps:
            project["use"]["channel"] = "browserstack"
            project["use"]["bstack:options"] = caps["bstack:options"]
        projects.append(project)
    return projects


# ============================================================================
# Dynamic Capability Builder (for runtime parametrization)
# ============================================================================

class CapabilityBuilder:
    """Fluent builder for custom capabilities at runtime"""

    def __init__(self):
        self._caps = BrowserCapability(browser="chromium")

    def browser(self, name: str, version: str = "latest") -> "CapabilityBuilder":
        self._caps.browser = name
        self._caps.browser_version = version
        return self

    def os(self, name: str, version: str) -> "CapabilityBuilder":
        self._caps.os = name
        self._caps.os_version = version
        return self

    def device(self, name: str, real_mobile: bool = True) -> "CapabilityBuilder":
        self._caps.device = name
        self._caps.real_mobile = real_mobile
        return self

    def session_name(self, name: str) -> "CapabilityBuilder":
        self._caps.name = name
        return self

    def build(self) -> Dict[str, Any]:
        return self._caps.to_playwright_caps()


# Convenience function
def capability() -> CapabilityBuilder:
    return CapabilityBuilder()