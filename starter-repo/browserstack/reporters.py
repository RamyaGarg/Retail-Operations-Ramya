"""
BrowserStack Reporters and Artifact Collection
Allure, JUnit, and BrowserStack-specific artifact attachment helpers.
"""

import os
import json
import base64
import asyncio
from pathlib import Path
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field
from datetime import datetime
from playwright.async_api import Page, BrowserContext
import logging

logger = logging.getLogger(__name__)


@dataclass
class TestResult:
    """Test result data for reporting"""
    name: str
    status: str  # passed, failed, skipped, broken
    duration_ms: float
    start_time: datetime
    end_time: datetime
    error: Optional[str] = None
    traceback: Optional[str] = None
    browser: str = ""
    os: str = ""
    device: str = ""
    session_id: str = ""
    video_url: str = ""
    logs: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


class AllureReporter:
    """Allure report generator for BrowserStack tests"""

    def __init__(self, output_dir: str = "allure-results"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.results: List[TestResult] = []
        self._attachments: Dict[str, List[Dict]] = {}

    def start_test(self, name: str, browser: str = "", os: str = "", device: str = "") -> TestResult:
        """Start tracking a test"""
        result = TestResult(
            name=name,
            status="running",
            duration_ms=0,
            start_time=datetime.now(),
            end_time=datetime.now(),
            browser=browser,
            os=os,
            device=device,
        )
        self.results.append(result)
        return result

    def finish_test(self, result: TestResult, status: str = "passed", error: str = None, traceback: str = None):
        """Finish tracking a test"""
        result.status = status
        result.end_time = datetime.now()
        result.duration_ms = (result.end_time - result.start_time).total_seconds() * 1000
        result.error = error
        result.traceback = traceback
        self._write_result(result)

    def _write_result(self, result: TestResult):
        """Write Allure result JSON file"""
        import uuid
        result_file = self.output_dir / f"{uuid.uuid4()}-result.json"

        allure_result = {
            "uuid": str(uuid.uuid4()),
            "historyId": f"{result.browser}-{result.name}",
            "name": result.name,
            "status": result.status,
            "statusDetails": {},
            "stage": "finished",
            "start": int(result.start_time.timestamp() * 1000),
            "stop": int(result.end_time.timestamp() * 1000),
            "labels": [
                {"name": "framework", "value": "playwright"},
                {"name": "language", "value": "python"},
                {"name": "browser", "value": result.browser},
            ],
            "parameters": [],
            "links": [],
            "attachments": self._attachments.get(result.name, []),
        }

        if result.os:
            allure_result["labels"].append({"name": "os", "value": result.os})
        if result.device:
            allure_result["labels"].append({"name": "device", "value": result.device})
        if result.session_id:
            allure_result["links"].append({
                "type": "browserstack_session",
                "url": f"https://automate.browserstack.com/dashboard/v2/sessions/{result.session_id}",
                "name": "BrowserStack Session"
            })
        if result.video_url:
            allure_result["links"].append({
                "type": "video",
                "url": result.video_url,
                "name": "Test Video"
            })

        if result.error:
            allure_result["statusDetails"]["message"] = result.error
            if result.traceback:
                allure_result["statusDetails"]["trace"] = result.traceback

        result_file.write_text(json.dumps(allure_result, indent=2))
        logger.debug(f"Allure result written: {result_file}")

    def add_attachment(self, test_name: str, name: str, content: bytes, mime_type: str = "application/octet-stream"):
        """Add attachment to test"""
        if test_name not in self._attachments:
            self._attachments[test_name] = []

        import uuid
        attachment_id = str(uuid.uuid4())
        attachment_file = self.output_dir / f"{attachment_id}-attachment.{mime_type.split('/')[-1]}"
        attachment_file.write_bytes(content)

        self._attachments[test_name].append({
            "name": name,
            "type": mime_type,
            "source": attachment_file.name,
        })

    def add_screenshot(self, test_name: str, name: str, screenshot: bytes):
        """Add screenshot attachment"""
        self.add_attachment(test_name, name, screenshot, "image/png")

    def add_log(self, test_name: str, name: str, content: str):
        """Add text log attachment"""
        self.add_attachment(test_name, name, content.encode(), "text/plain")

    def add_json(self, test_name: str, name: str, data: Dict):
        """Add JSON attachment"""
        self.add_attachment(test_name, name, json.dumps(data, indent=2).encode(), "application/json")


class JUnitReporter:
    """JUnit XML report generator"""

    def __init__(self, output_dir: str = "junit-results"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.test_cases: List[Dict] = []

    def add_test_case(self, result: TestResult):
        """Add test case to JUnit report"""
        case = {
            "name": result.name,
            "classname": f"{result.browser}.{result.os}",
            "time": result.duration_ms / 1000,
            "status": result.status,
        }
        if result.error:
            case["failure"] = {
                "message": result.error,
                "type": "AssertionError" if result.status == "failed" else "Error",
            }
        if result.traceback:
            case["failure"]["content"] = result.traceback
        if result.session_id:
            case["system-out"] = f"BrowserStack Session: {result.session_id}\nVideo: {result.video_url}"
        self.test_cases.append(case)

    def write(self, suite_name: str = "BrowserStack Tests"):
        """Write JUnit XML file"""
        from xml.etree.ElementTree import Element, SubElement, ElementTree

        testsuite = Element("testsuite")
        testsuite.set("name", suite_name)
        testsuite.set("tests", str(len(self.test_cases)))
        testsuite.set("failures", str(sum(1 for c in self.test_cases if c["status"] == "failed")))
        testsuite.set("errors", str(sum(1 for c in self.test_cases if c["status"] in ("error", "broken"))))
        testsuite.set("skipped", str(sum(1 for c in self.test_cases if c["status"] == "skipped")))
        testsuite.set("time", str(sum(c["time"] for c in self.test_cases)))

        for case in self.test_cases:
            testcase = SubElement(testsuite, "testcase")
            testcase.set("name", case["name"])
            testcase.set("classname", case["classname"])
            testcase.set("time", f"{case['time']:.3f}")

            if case["status"] == "failed":
                failure = SubElement(testcase, "failure")
                failure.set("message", case["failure"]["message"])
                failure.set("type", case["failure"]["type"])
                if "content" in case["failure"]:
                    failure.text = case["failure"]["content"]
            elif case["status"] == "skipped":
                SubElement(testcase, "skipped")
            elif case["status"] in ("error", "broken"):
                error = SubElement(testcase, "error")
                error.set("message", case.get("failure", {}).get("message", "Error"))
                if "content" in case.get("failure", {}):
                    error.text = case["failure"]["content"]

            if "system-out" in case:
                system_out = SubElement(testcase, "system-out")
                system_out.text = case["system-out"]

        output_file = self.output_dir / f"junit-{suite_name.lower().replace(' ', '-')}.xml"
        ElementTree(testsuite).write(output_file, encoding="utf-8", xml_declaration=True)
        logger.info(f"JUnit report written: {output_file}")


class BrowserStackArtifactCollector:
    """
    Collects BrowserStack artifacts: video, logs, screenshots, network logs.
    Requires BrowserStack REST API access (username + access_key).
    """

    def __init__(self, username: str = None, access_key: str = None):
        self.username = username or os.environ.get("BROWSERSTACK_USERNAME")
        self.access_key = access_key or os.environ.get("BROWSERSTACK_ACCESS_KEY")
        self.base_url = "https://api.browserstack.com/automate"

    async def get_session_details(self, session_id: str) -> Optional[Dict]:
        """Get session details including video URL, logs"""
        if not self.username or not self.access_key:
            logger.warning("BrowserStack credentials not configured")
            return None

        import aiohttp
        auth = aiohttp.BasicAuth(self.username, self.access_key)
        url = f"{self.base_url}/sessions/{session_id}.json"

        try:
            async with aiohttp.ClientSession(auth=auth) as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        return await resp.json()
                    else:
                        logger.error(f"Failed to get session {session_id}: {resp.status}")
                        return None
        except Exception as e:
            logger.error(f"Error fetching session: {e}")
            return None

    async def get_session_video(self, session_id: str) -> Optional[str]:
        """Get video URL for session"""
        details = await self.get_session_details(session_id)
        if details:
            return details.get("automation_session", {}).get("video_url")
        return None

    async def get_session_logs(self, session_id: str, log_type: str = "browser") -> Optional[str]:
        """Get logs for session (browser, driver, network, console)"""
        if not self.username or not self.access_key:
            return None

        import aiohttp
        auth = aiohttp.BasicAuth(self.username, self.access_key)
        url = f"{self.base_url}/sessions/{session_id}/{log_type}_logs.json"

        try:
            async with aiohttp.ClientSession(auth=auth) as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return json.dumps(data, indent=2)
                    return None
        except Exception as e:
            logger.error(f"Error fetching {log_type} logs: {e}")
            return None

    async def collect_all(self, session_id: str) -> Dict[str, Any]:
        """Collect all artifacts for a session"""
        artifacts = {
            "session_id": session_id,
            "video_url": None,
            "browser_logs": None,
            "driver_logs": None,
            "network_logs": None,
            "console_logs": None,
        }

        # Collect in parallel
        results = await asyncio.gather(
            self.get_session_video(session_id),
            self.get_session_logs(session_id, "browser"),
            self.get_session_logs(session_id, "driver"),
            self.get_session_logs(session_id, "network"),
            self.get_session_logs(session_id, "console"),
            return_exceptions=True
        )

        artifacts["video_url"] = results[0] if not isinstance(results[0], Exception) else None
        artifacts["browser_logs"] = results[1] if not isinstance(results[1], Exception) else None
        artifacts["driver_logs"] = results[2] if not isinstance(results[2], Exception) else None
        artifacts["network_logs"] = results[3] if not isinstance(results[3], Exception) else None
        artifacts["console_logs"] = results[4] if not isinstance(results[4], Exception) else None

        return artifacts


# ============================================================================
# Playwright Integration Helpers
# ============================================================================

async def attach_artifacts_to_allure(
    allure: AllureReporter,
    test_name: str,
    page: Page,
    context: BrowserContext,
    session_id: str = "",
    collector: BrowserStackArtifactCollector = None
):
    """Attach all available artifacts to Allure report"""
    # Screenshot
    try:
        screenshot = await page.screenshot(full_page=True)
        allure.add_screenshot(test_name, "screenshot-final", screenshot)
    except Exception as e:
        logger.debug(f"Screenshot failed: {e}")

    # Browser console logs
    try:
        logs = []
        page.on("console", lambda msg: logs.append(f"[{msg.type}] {msg.text}"))
        if logs:
            allure.add_log(test_name, "console-logs", "\n".join(logs))
    except Exception:
        pass

    # BrowserStack artifacts
    if collector and session_id:
        artifacts = await collector.collect_all(session_id)
        if artifacts["video_url"]:
            allure.add_attachment(test_name, "video-url", artifacts["video_url"].encode(), "text/uri-list")
        if artifacts["browser_logs"]:
            allure.add_log(test_name, "browserstack-browser-logs", artifacts["browser_logs"])
        if artifacts["network_logs"]:
            allure.add_log(test_name, "browserstack-network-logs", artifacts["network_logs"])
        if artifacts["console_logs"]:
            allure.add_log(test_name, "browserstack-console-logs", artifacts["console_logs"])

    # Test metadata
    allure.add_json(test_name, "test-metadata", {
        "url": page.url,
        "viewport": page.viewport_size,
        "user_agent": await page.evaluate("() => navigator.userAgent"),
        "session_id": session_id,
        "timestamp": datetime.now().isoformat(),
    })


async def get_browserstack_session_id(page: Page) -> str:
    """Extract BrowserStack session ID from page"""
    try:
        # BrowserStack sets this in the page
        session_id = await page.evaluate("() => window.browserstack_session_id || ''")
        if session_id:
            return session_id
    except Exception:
        pass

    # Try from CDP connection URL
    try:
        cdp_url = page.context.browser.ws_endpoint
        if cdp_url and "sessionId=" in cdp_url:
            return cdp_url.split("sessionId=")[1].split("&")[0]
    except Exception:
        pass

    return ""


# ============================================================================
# Pytest Integration
# ============================================================================

def pytest_configure(config):
    """Pytest hook to add custom markers"""
    config.addinivalue_line("markers", "browserstack: mark test as BrowserStack test")
    config.addinivalue_line("markers", "local: mark test as local-only test")
    config.addinivalue_line("markers", "mobile: mark test as mobile test")
    config.addinivalue_line("markers", "desktop: mark test as desktop test")


def pytest_sessionstart(session):
    """Initialize reporters at session start"""
    session.allure_reporter = AllureReporter()
    session.junit_reporter = JUnitReporter()


def pytest_sessionfinish(session, exitstatus):
    """Write reports at session end"""
    if hasattr(session, "junit_reporter"):
        session.junit_reporter.write()
    # Allure writes incrementally


def pytest_runtest_makereport(item, call):
    """Capture test result for reporters"""
    if call.when == "call":
        # Get AllureReporter from session
        allure = getattr(item.session, "allure_reporter", None)
        junit = getattr(item.session, "junit_reporter", None)

        if allure or junit:
            # Extract test info
            browser = getattr(item, "browser_name", "chromium")
            os_name = getattr(item, "os_name", "Windows")
            device = getattr(item, "device_name", "")
            session_id = getattr(item, "browserstack_session_id", "")

            result = TestResult(
                name=item.name,
                status="passed" if call.excinfo is None else "failed",
                duration_ms=call.duration * 1000,
                start_time=datetime.fromtimestamp(call.start),
                end_time=datetime.fromtimestamp(call.stop),
                browser=browser,
                os=os_name,
                device=device,
                session_id=session_id,
            )

            if call.excinfo:
                result.error = str(call.excinfo.value)
                import traceback
                result.traceback = "".join(traceback.format_exception(
                    call.excinfo.type, call.excinfo.value, call.excinfo.tb
                ))

            if allure:
                allure.finish_test(result)
            if junit:
                junit.add_test_case(result)