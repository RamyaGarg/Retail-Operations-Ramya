"""
Network Mocking and Interception Utilities
Deterministic testing by mocking external API dependencies.
"""

import json
import re
from typing import Dict, Any, Optional, List, Callable, Union
from dataclasses import dataclass, field
from playwright.async_api import Page, Route, Request, Response
import logging

logger = logging.getLogger(__name__)


@dataclass
class MockRoute:
    """Single route mock definition"""
    url_pattern: str  # Glob pattern or regex
    method: str = "GET"
    response_json: Any = None
    response_body: str = ""
    status: int = 200
    headers: Dict[str, str] = field(default_factory=dict)
    delay_ms: int = 0
    times: int = -1  # -1 = unlimited
    _hit_count: int = 0

    def matches(self, request: Request) -> bool:
        """Check if request matches this mock"""
        if self.method != "*" and self.method.upper() != request.method.upper():
            return False

        # Check URL pattern (supports glob and regex)
        if self.url_pattern.startswith("^") and self.url_pattern.endswith("$"):
            # Regex pattern
            return bool(re.match(self.url_pattern, request.url))
        else:
            # Glob pattern - convert to regex
            pattern = self.url_pattern.replace(".", r"\.").replace("*", ".*").replace("?", ".")
            return bool(re.match(f"^{pattern}$", request.url))

    def should_respond(self) -> bool:
        """Check if mock should respond (based on hit count)"""
        if self.times == -1:
            return True
        return self._hit_count < self.times

    def increment(self):
        self._hit_count += 1


class NetworkMocker:
    """
    Network interception and mocking for deterministic tests.
    Usage:
        mocker = NetworkMocker(page)
        mocker.mock("**/api/users**", response_json={"users": []})
        mocker.mock("POST **/api/login", response_json={"token": "fake"}, status=200)
        await mocker.start()
        # Run test...
        await mocker.stop()
    """

    def __init__(self, page: Page):
        self.page = page
        self.mocks: List[MockRoute] = []
        self._handler_attached = False
        self._original_routes: List[Route] = []

    def mock(
        self,
        url_pattern: str,
        method: str = "GET",
        response_json: Any = None,
        response_body: str = "",
        status: int = 200,
        headers: Dict[str, str] = None,
        delay_ms: int = 0,
        times: int = -1,
    ) -> MockRoute:
        """Add a mock route"""
        mock = MockRoute(
            url_pattern=url_pattern,
            method=method.upper(),
            response_json=response_json,
            response_body=response_body,
            status=status,
            headers=headers or {},
            delay_ms=delay_ms,
            times=times,
        )
        self.mocks.append(mock)
        logger.debug(f"Added mock: {method} {url_pattern} -> {status}")
        return mock

    def mock_get(self, url_pattern: str, **kwargs) -> MockRoute:
        return self.mock(url_pattern, "GET", **kwargs)

    def mock_post(self, url_pattern: str, **kwargs) -> MockRoute:
        return self.mock(url_pattern, "POST", **kwargs)

    def mock_put(self, url_pattern: str, **kwargs) -> MockRoute:
        return self.mock(url_pattern, "PUT", **kwargs)

    def mock_delete(self, url_pattern: str, **kwargs) -> MockRoute:
        return self.mock(url_pattern, "DELETE", **kwargs)

    def mock_any(self, url_pattern: str, **kwargs) -> MockRoute:
        return self.mock(url_pattern, "*", **kwargs)

    async def start(self):
        """Start intercepting network requests"""
        if self._handler_attached:
            return

        async def handle_route(route: Route):
            request = route.request

            # Find matching mock
            for mock in self.mocks:
                if mock.matches(request) and mock.should_respond():
                    mock.increment()
                    logger.debug(f"Mock hit: {request.method} {request.url} ({mock._hit_count}/{mock.times if mock.times > 0 else '∞'})")

                    # Build response
                    if mock.delay_ms > 0:
                        import asyncio
                        await asyncio.sleep(mock.delay_ms / 1000)

                    response_headers = {
                        "Content-Type": "application/json",
                        **mock.headers,
                    }

                    if mock.response_json is not None:
                        body = json.dumps(mock.response_json)
                    else:
                        body = mock.response_body

                    await route.fulfill(
                        status=mock.status,
                        headers=response_headers,
                        body=body,
                    )
                    return

            # No mock matched - continue normally
            await route.continue_()

        await self.page.route("**/*", handle_route)
        self._handler_attached = True
        logger.info("Network mocker started")

    async def stop(self):
        """Stop intercepting"""
        if self._handler_attached:
            await self.page.unroute("**/*")
            self._handler_attached = False
            logger.info("Network mocker stopped")

    def reset(self):
        """Reset all mock hit counts"""
        for mock in self.mocks:
            mock._hit_count = 0

    def get_hit_counts(self) -> Dict[str, int]:
        """Get hit counts for all mocks"""
        return {mock.url_pattern: mock._hit_count for mock in self.mocks}

    def assert_all_called(self, min_calls: int = 1):
        """Assert all mocks were called at least min_calls times"""
        for mock in self.mocks:
            if mock._hit_count < min_calls:
                raise AssertionError(
                    f"Mock {mock.method} {mock.url_pattern} called {mock._hit_count} times, expected at least {min_calls}"
                )


# ============================================================================
# Pre-built Mocks for Common Services
# ============================================================================

class CommonMocks:
    """Pre-configured mocks for common external services"""

    @staticmethod
    def mock_httpbin(page: Page) -> NetworkMocker:
        """Mock httpbin.org endpoints"""
        mocker = NetworkMocker(page)

        # GET /status/{code}
        mocker.mock_get(
            "**/httpbin.org/status/*",
            response_json={"status": "mocked"},
            status=200,
        )

        # GET /get
        mocker.mock_get(
            "**/httpbin.org/get",
            response_json={"args": {}, "headers": {}, "origin": "127.0.0.1", "url": "https://httpbin.org/get"},
        )

        # POST /post
        mocker.mock_post(
            "**/httpbin.org/post",
            response_json={"json": {}, "form": {}, "files": {}},
        )

        # GET /delay/{seconds}
        mocker.mock_get(
            "**/httpbin.org/delay/*",
            response_json={"delayed": True},
            delay_ms=100,
        )

        # GET /uuid
        mocker.mock_get(
            "**/httpbin.org/uuid",
            response_json={"uuid": "mocked-uuid-1234-5678"},
        )

        return mocker

    @staticmethod
    def mock_github_api(page: Page) -> NetworkMocker:
        """Mock GitHub REST API"""
        mocker = NetworkMocker(page)

        # GET /user
        mocker.mock_get(
            "**/api.github.com/user",
            response_json={"login": "testuser", "id": 12345, "name": "Test User"},
        )

        # GET /repos/{owner}/{repo}
        mocker.mock_get(
            "**/api.github.com/repos/*/*",
            response_json={"full_name": "test/repo", "private": False},
        )

        # POST /repos/{owner}/{repo}/pulls
        mocker.mock_post(
            "**/api.github.com/repos/*/*/pulls",
            response_json={"number": 1, "html_url": "https://github.com/test/repo/pull/1"},
            status=201,
        )

        return mocker

    @staticmethod
    def mock_slack_api(page: Page) -> NetworkMocker:
        """Mock Slack Web API"""
        mocker = NetworkMocker(page)

        mocker.mock_post(
            "**/slack.com/api/chat.postMessage",
            response_json={"ok": True, "channel": "C123", "ts": "1234567890.123456"},
        )

        mocker.mock_post(
            "**/slack.com/api/conversations.list",
            response_json={"ok": True, "channels": [{"id": "C123", "name": "general"}]},
        )

        return mocker

    @staticmethod
    def mock_stripe_api(page: Page) -> NetworkMocker:
        """Mock Stripe API"""
        mocker = NetworkMocker(page)

        mocker.mock_post(
            "**/api.stripe.com/v1/payment_intents",
            response_json={"id": "pi_mock", "status": "succeeded", "amount": 1000},
        )

        mocker.mock_post(
            "**/api.stripe.com/v1/customers",
            response_json={"id": "cus_mock", "email": "test@example.com"},
        )

        return mocker

    @staticmethod
    def mock_auth0(page: Page) -> NetworkMocker:
        """Mock Auth0 authentication"""
        mocker = NetworkMocker(page)

        mocker.mock_post(
            "**/auth0.com/oauth/token",
            response_json={
                "access_token": "mock-access-token",
                "token_type": "Bearer",
                "expires_in": 86400,
            },
        )

        mocker.mock_get(
            "**/auth0.com/userinfo",
            response_json={"sub": "auth0|12345", "email": "test@example.com", "name": "Test User"},
        )

        return mocker


# ============================================================================
# Request/Response Modification (Advanced)
# ============================================================================

class RequestModifier:
    """Modify requests on the fly (headers, body, redirect)"""

    def __init__(self, page: Page):
        self.page = page
        self.modifiers: List[Callable[[Request], Optional[Dict]]] = []
        self._attached = False

    def add_modifier(self, modifier: Callable[[Request], Optional[Dict]]):
        """Add a request modifier function.
        Returns dict with optional keys: url, method, headers, post_data
        Return None to not modify.
        """
        self.modifiers.append(modifier)

    def add_header(self, header: str, value: str, url_pattern: str = "**"):
        """Add header to matching requests"""
        def modifier(req: Request):
            if self._match_url(req.url, url_pattern):
                return {"headers": {**req.headers, header: value}}
            return None
        self.add_modifier(modifier)

    def add_auth_header(self, token: str, url_pattern: str = "**"):
        """Add Authorization header"""
        self.add_header("Authorization", f"Bearer {token}", url_pattern)

    def _match_url(self, url: str, pattern: str) -> bool:
        if pattern == "**":
            return True
        p = pattern.replace(".", r"\.").replace("*", ".*").replace("?", ".")
        return bool(re.match(f"^{p}$", url))

    async def start(self):
        if self._attached:
            return

        async def handle_route(route: Route):
            request = route.request

            # Apply modifiers
            modified = {}
            for modifier in self.modifiers:
                result = modifier(request)
                if result:
                    modified.update(result)

            if modified:
                await route.continue_(
                    url=modified.get("url"),
                    method=modified.get("method"),
                    headers=modified.get("headers"),
                    post_data=modified.get("post_data"),
                )
            else:
                await route.continue_()

        await self.page.route("**/*", handle_route)
        self._attached = True

    async def stop(self):
        if self._attached:
            await self.page.unroute("**/*")
            self._attached = False


class ResponseModifier:
    """Modify responses on the fly"""

    def __init__(self, page: Page):
        self.page = page
        self.modifiers: List[Callable[[Response], Optional[Dict]]] = []
        self._attached = False

    def add_modifier(self, modifier: Callable[[Response], Optional[Dict]]):
        """Add a response modifier.
        Returns dict with optional keys: status, headers, body
        """
        self.modifiers.append(modifier)

    def override_status(self, status: int, url_pattern: str = "**"):
        """Override response status for matching URLs"""
        def modifier(resp: Response):
            if self._match_url(resp.url, url_pattern):
                return {"status": status}
            return None
        self.add_modifier(modifier)

    def inject_script(self, script: str, url_pattern: str = "**"):
        """Inject script into HTML responses"""
        def modifier(resp: Response):
            if self._match_url(resp.url, url_pattern) and "text/html" in resp.headers.get("content-type", ""):
                return {"body": script}  # Note: This is simplified
            return None
        self.add_modifier(modifier)

    def _match_url(self, url: str, pattern: str) -> bool:
        if pattern == "**":
            return True
        p = pattern.replace(".", r"\.").replace("*", ".*").replace("?", ".")
        return bool(re.match(f"^{p}$", url))

    async def start(self):
        if self._attached:
            return

        # Response modification requires intercepting and re-serving
        # This is more complex - for now, log responses
        self.page.on("response", lambda resp: logger.debug(f"Response: {resp.status} {resp.url}"))
        self._attached = True

    async def stop(self):
        self._attached = False


# ============================================================================
# Recording/Playback (for offline testing)
# ============================================================================

class NetworkRecorder:
    """Record network interactions for later playback"""

    def __init__(self, page: Page):
        self.page = page
        self.recordings: List[Dict] = []
        self._attached = False

    async def start(self):
        if self._attached:
            return

        async def handle_request(request: Request):
            # Don't record our own mock requests
            if not request.url.startswith("data:"):
                self.recordings.append({
                    "type": "request",
                    "url": request.url,
                    "method": request.method,
                    "headers": dict(request.headers),
                    "post_data": request.post_data,
                    "timestamp": request.timing.start_time if request.timing else 0,
                })

        async def handle_response(response: Response):
            self.recordings.append({
                "type": "response",
                "url": response.url,
                "status": response.status,
                "headers": dict(response.headers),
                "timestamp": 0,  # Response doesn't have timing
            })

        self.page.on("request", handle_request)
        self.page.on("response", handle_response)
        self._attached = True

    async def stop(self):
        if self._attached:
            self.page.remove_listener("request", handle_request)
            self.page.remove_listener("response", handle_response)
            self._attached = True

    def save(self, path: str):
        """Save recordings to file"""
        import json
        Path(path).write_text(json.dumps(self.recordings, indent=2))

    @classmethod
    def load(cls, path: str) -> List[Dict]:
        """Load recordings from file"""
        import json
        return json.loads(Path(path).read_text())


class NetworkPlayer:
    """Playback recorded network interactions"""

    def __init__(self, page: Page, recordings: List[Dict]):
        self.page = page
        self.recordings = recordings
        self.responses: Dict[str, Dict] = {}
        self._attached = False

        # Index responses by URL
        for rec in recordings:
            if rec["type"] == "response":
                self.responses[rec["url"]] = rec

    async def start(self):
        if self._attached:
            return

        async def handle_route(route: Route):
            request = route.request
            url = request.url

            if url in self.responses:
                resp = self.responses[url]
                await route.fulfill(
                    status=resp["status"],
                    headers=resp["headers"],
                    body="",  # Body not recorded in this simple version
                )
            else:
                await route.continue_()

        await self.page.route("**/*", handle_route)
        self._attached = True

    async def stop(self):
        if self._attached:
            await self.page.unroute("**/*")
            self._attached = False


# ============================================================================
# Convenience Functions
# ============================================================================

async def mock_external_apis(page: Page, services: List[str] = None) -> NetworkMocker:
    """
    Mock common external APIs.
    services: ['httpbin', 'github', 'slack', 'stripe', 'auth0'] or None for all
    """
    mocker = NetworkMocker(page)

    all_mocks = {
        "httpbin": CommonMocks.mock_httpbin,
        "github": CommonMocks.mock_github_api,
        "slack": CommonMocks.mock_slack_api,
        "stripe": CommonMocks.mock_stripe_api,
        "auth0": CommonMocks.mock_auth0,
    }

    if services is None:
        services = list(all_mocks.keys())

    for service in services:
        if service in all_mocks:
            all_mocks[service](page)

    await mocker.start()
    return mocker


async def record_network(page: Page, output_path: str) -> NetworkRecorder:
    """Record all network activity to file"""
    recorder = NetworkRecorder(page)
    await recorder.start()
    return recorder


# Export
__all__ = [
    "NetworkMocker",
    "MockRoute",
    "CommonMocks",
    "RequestModifier",
    "ResponseModifier",
    "NetworkRecorder",
    "NetworkPlayer",
    "mock_external_apis",
    "record_network",
]