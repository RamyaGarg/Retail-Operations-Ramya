"""
BrowserStack Configuration Module
Centralized configuration management for BrowserStack testing.
"""

import os
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from pathlib import Path


@dataclass
class BrowserStackConfig:
    """
    Complete BrowserStack configuration from environment variables.
    All settings can be overridden via environment variables.
    """

    # Authentication (REQUIRED)
    username: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_USERNAME", ""))
    access_key: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_ACCESS_KEY", ""))

    # Connection
    hub_url: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_HUB_URL", "https://hub.browserstack.com/wd/hub"))
    cdp_url: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_CDP_URL", "wss://cdp.browserstack.com/playwright"))

    # Build / Project identification
    build_name: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_BUILD_NAME", "local-build"))
    project_name: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_PROJECT_NAME", "starter-repo"))
    session_name: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_SESSION_NAME", "e2e-test"))

    # Local tunnel
    local: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_LOCAL", "false").lower() == "true")
    local_identifier: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_LOCAL_IDENTIFIER", ""))

    # Debugging / Artifacts
    debug: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_DEBUG", "true").lower() == "true")
    video: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_VIDEO", "true").lower() == "true")
    network_logs: bool = field(default_factory=lambda: os.environ.get("BROWSERSTACK_NETWORK_LOGS", "true").lower() == "true")
    console_logs: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_CONSOLE_LOGS", "info"))  # info, debug, warn, error, disable
    appium_version: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_APPIUM_VERSION", "2.0.0"))

    # Timeouts
    idle_timeout: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_IDLE_TIMEOUT", "90")))
    max_duration: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_MAX_DURATION", "1800")))  # 30 min
    command_timeout: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_COMMAND_TIMEOUT", "300")))  # 5 min

    # Parallel execution
    max_parallel: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_MAX_PARALLEL", "5")))
    shard_index: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_SHARD_INDEX", "0")))
    shard_total: int = field(default_factory=lambda: int(os.environ.get("BROWSERSTACK_SHARD_TOTAL", "1")))

    # Test configuration
    base_url: str = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_BASE_URL", "http://localhost:8000"))
    test_match: str = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_TEST_MATCH", "**/*.e2e.py"))
    test_dir: str = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_TEST_DIR", "tests/e2e"))

    # Retry config
    retries: int = field(default_factory=lambda: int(os.environ.get("PLAYWRIGHT_RETRIES", "2")))
    retry_timeout: int = field(default_factory=lambda: int(os.environ.get("PLAYWRIGHT_RETRY_TIMEOUT", "10000")))

    # Artifacts
    trace: str = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_TRACE", "on-first-retry"))
    screenshot: str = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_SCREENSHOT", "only-on-failure"))
    video_mode: str = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_VIDEO", "retain-on-failure"))

    # Reporters
    reporters: List[str] = field(default_factory=lambda: os.environ.get("PLAYWRIGHT_REPORTERS", "list,html,json").split(","))

    # CI detection
    is_ci: bool = field(default_factory=lambda: os.environ.get("CI", "false").lower() == "true")
    is_github_actions: bool = field(default_factory=lambda: os.environ.get("GITHUB_ACTIONS", "false").lower() == "true")

    # BrowserStack specific
    selenium_version: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_SELENIUM_VERSION", "4.0.0"))
    resolution: str = field(default_factory=lambda: os.environ.get("BROWSERSTACK_RESOLUTION", "1920x1080"))

    # Custom capabilities
    custom_caps: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        # Parse custom capabilities from env if present
        custom_caps_env = os.environ.get("BROWSERSTACK_CUSTOM_CAPS", "")
        if custom_caps_env:
            try:
                import json
                self.custom_caps = json.loads(custom_caps_env)
            except Exception:
                pass

    def is_configured(self) -> bool:
        """Check if required credentials are present"""
        return bool(self.username and self.access_key)

    def get_connect_url(self) -> str:
        """Get Playwright connect URL for BrowserStack"""
        if not self.is_configured():
            return ""
        return f"{self.cdp_url}?caps={self._encode_caps()}"

    def _encode_caps(self) -> str:
        """Encode capabilities for CDP URL"""
        import urllib.parse
        import json
        caps = self.get_bstack_options()
        return urllib.parse.quote(json.dumps(caps))

    def get_bstack_options(self) -> Dict[str, Any]:
        """Get bstack:options dictionary"""
        opts = {
            "userName": self.username,
            "accessKey": self.access_key,
            "buildName": self.build_name,
            "projectName": self.project_name,
            "sessionName": self.session_name,
            "local": self.local,
            "debug": self.debug,
            "video": self.video,
            "networkLogs": self.network_logs,
            "consoleLogs": self.console_logs,
            "idleTimeout": self.idle_timeout,
            "maxDuration": self.max_duration,
            "seleniumVersion": self.selenium_version,
            "resolution": self.resolution,
        }
        if self.local_identifier:
            opts["localIdentifier"] = self.local_identifier
        opts.update(self.custom_caps)
        return opts

    def get_playwright_launch_options(self, browser_caps: Dict[str, Any] = None) -> Dict[str, Any]:
        """Get options for playwright.connect() or browser.launch()"""
        opts = {
            "headless": True,
        }

        if self.is_configured() and browser_caps:
            # For BrowserStack: use connect over CDP
            opts["browser_ws_endpoint"] = self.get_connect_url()
        elif browser_caps:
            # For local: use launch with browserName
            opts["browserName"] = browser_caps.get("browserName", "chromium")

        return opts

    def to_dict(self) -> Dict[str, Any]:
        """Export config as dictionary (sanitized - no secrets)"""
        return {
            "username": "***" if self.username else "",
            "access_key": "***" if self.access_key else "",
            "hub_url": self.hub_url,
            "build_name": self.build_name,
            "project_name": self.project_name,
            "local": self.local,
            "debug": self.debug,
            "video": self.video,
            "max_parallel": self.max_parallel,
            "base_url": self.base_url,
            "is_ci": self.is_ci,
            "is_configured": self.is_configured(),
        }

    @classmethod
    def from_file(cls, path: str = ".browserstack.env") -> "BrowserStackConfig":
        """Load config from .env file"""
        env_path = Path(path)
        if env_path.exists():
            from dotenv import load_dotenv
            load_dotenv(env_path)
        return cls()

    @classmethod
    def create_sample_env(cls, path: str = ".browserstack.env.example"):
        """Create sample .env file"""
        content = """# BrowserStack Configuration
# Copy to .browserstack.env and fill in your credentials

# REQUIRED: Get from https://www.browserstack.com/accounts/settings
BROWSERSTACK_USERNAME=your_username
BROWSERSTACK_ACCESS_KEY=your_access_key

# Optional: BrowserStack Hub URL (usually don't change)
BROWSERSTACK_HUB_URL=https://hub.browserstack.com/wd/hub
BROWSERSTACK_CDP_URL=wss://cdp.browserstack.com/playwright

# Build / Project identification
BROWSERSTACK_BUILD_NAME=my-build-$(date +%s)
BROWSERSTACK_PROJECT_NAME=starter-repo
BROWSERSTACK_SESSION_NAME=e2e-test

# Local tunnel for localhost testing
BROWSERSTACK_LOCAL=false
BROWSERSTACK_LOCAL_IDENTIFIER=

# Debugging / Artifacts
BROWSERSTACK_DEBUG=true
BROWSERSTACK_VIDEO=true
BROWSERSTACK_NETWORK_LOGS=true
BROWSERSTACK_CONSOLE_LOGS=info  # info, debug, warn, error, disable

# Timeouts (seconds)
BROWSERSTACK_IDLE_TIMEOUT=90
BROWSERSTACK_MAX_DURATION=1800
BROWSERSTACK_COMMAND_TIMEOUT=300

# Parallel execution
BROWSERSTACK_MAX_PARALLEL=5
BROWSERSTACK_SHARD_INDEX=0
BROWSERSTACK_SHARD_TOTAL=1

# Test configuration
PLAYWRIGHT_BASE_URL=http://localhost:8000
PLAYWRIGHT_TEST_DIR=tests/e2e
PLAYWRIGHT_TEST_MATCH=**/*.e2e.py
PLAYWRIGHT_RETRIES=2
PLAYWRIGHT_RETRY_TIMEOUT=10000
PLAYWRIGHT_TRACE=on-first-retry
PLAYWRIGHT_SCREENSHOT=only-on-failure
PLAYWRIGHT_VIDEO=retain-on-failure
PLAYWRIGHT_REPORTERS=list,html,json

# BrowserStack specific
BROWSERSTACK_SELENIUM_VERSION=4.0.0
BROWSERSTACK_RESOLUTION=1920x1080
BROWSERSTACK_APPIUM_VERSION=2.0.0

# Custom capabilities (JSON)
# BROWSERSTACK_CUSTOM_CAPS={"customKey": "customValue"}
"""
        Path(path).write_text(content)
        print(f"Created sample config at {path}")


# Global config instance
config = BrowserStackConfig()


def get_config() -> BrowserStackConfig:
    """Get global config instance"""
    return config


def reload_config() -> BrowserStackConfig:
    """Reload config from environment (useful after env changes)"""
    global config
    config = BrowserStackConfig()
    return config