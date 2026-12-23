"""
BrowserStack Local Tunnel Manager
Manages the BrowserStack Local binary for secure testing of localhost/internal URLs.
"""

import os
import subprocess
import asyncio
import atexit
import signal
import time
from pathlib import Path
from typing import Optional, List
from dataclasses import dataclass
import platform
import logging

logger = logging.getLogger(__name__)


@dataclass
class LocalTunnelConfig:
    """Configuration for BrowserStack Local"""
    access_key: str = ""
    local_identifier: str = ""
    binary_path: str = ""
    verbose: bool = True
    force: bool = True
    only_automate: bool = True
    force_local: bool = False
    proxy_host: str = ""
    proxy_port: int = 0
    proxy_user: str = ""
    proxy_pass: str = ""
    folder: str = ""
    host: str = "hub.browserstack.com"


class LocalTunnelManager:
    """
    Manages BrowserStack Local binary lifecycle.
    - Downloads binary if not present
    - Starts/stops tunnel
    - Handles cleanup on exit
    """

    BINARY_URLS = {
        "windows": "https://www.browserstack.com/browserstack-local/BrowserStackLocal.exe",
        "darwin": "https://www.browserstack.com/browserstack-local/BrowserStackLocal-darwin-x64",
        "linux": "https://www.browserstack.com/browserstack-local/BrowserStackLocal-linux-x64",
    }

    BINARY_NAMES = {
        "windows": "BrowserStackLocal.exe",
        "darwin": "BrowserStackLocal",
        "linux": "BrowserStackLocal",
    }

    def __init__(self, config: LocalTunnelConfig = None):
        self.config = config or LocalTunnelConfig()
        self.process: Optional[subprocess.Popen] = None
        self.binary_path: Optional[Path] = None
        self._started = False
        atexit.register(self.stop)

    def _get_platform(self) -> str:
        system = platform.system().lower()
        if system == "windows":
            return "windows"
        elif system == "darwin":
            return "darwin"
        return "linux"

    def _get_binary_dir(self) -> Path:
        """Get directory for binary storage"""
        # Use project root / .browserstack-local
        root = Path(__file__).parent.parent
        return root / ".browserstack-local"

    def _get_binary_path(self) -> Path:
        """Get full path to binary"""
        plat = self._get_platform()
        binary_name = self.BINARY_NAMES[plat]
        return self._get_binary_dir() / binary_name

    async def ensure_binary(self) -> Path:
        """Download binary if not present"""
        binary_path = self._get_binary_path()

        if binary_path.exists():
            # Make executable on Unix
            if platform.system() != "Windows":
                binary_path.chmod(0o755)
            self.binary_path = binary_path
            return binary_path

        # Create directory
        binary_dir = self._get_binary_dir()
        binary_dir.mkdir(parents=True, exist_ok=True)

        # Download
        plat = self._get_platform()
        url = self.BINARY_URLS[plat]
        logger.info(f"Downloading BrowserStack Local from {url}")

        try:
            import urllib.request
            urllib.request.urlretrieve(url, binary_path)

            if platform.system() != "Windows":
                binary_path.chmod(0o755)

            logger.info(f"Binary saved to {binary_path}")
        except Exception as e:
            logger.error(f"Failed to download binary: {e}")
            raise

        self.binary_path = binary_path
        return binary_path

    def _build_args(self) -> List[str]:
        """Build command line arguments"""
        args = [str(self.binary_path)]

        # Required: access key
        if self.config.access_key:
            args.extend(["-key", self.config.access_key])
        elif os.environ.get("BROWSERSTACK_ACCESS_KEY"):
            args.extend(["-key", os.environ["BROWSERSTACK_ACCESS_KEY"]])
        else:
            raise ValueError("BROWSERSTACK_ACCESS_KEY not set")

        # Optional: local identifier
        identifier = self.config.local_identifier or os.environ.get("BROWSERSTACK_LOCAL_IDENTIFIER", "")
        if identifier:
            args.extend(["-localIdentifier", identifier])

        # Optional: verbose
        if self.config.verbose:
            args.append("-v")

        # Optional: force
        if self.config.force:
            args.append("-force")

        # Optional: only automate
        if self.config.only_automate:
            args.append("-onlyAutomate")

        # Optional: force local
        if self.config.force_local:
            args.append("-forcelocal")

        # Optional: proxy
        if self.config.proxy_host:
            args.extend(["-proxyHost", self.config.proxy_host])
        if self.config.proxy_port:
            args.extend(["-proxyPort", str(self.config.proxy_port)])
        if self.config.proxy_user:
            args.extend(["-proxyUser", self.config.proxy_user])
        if self.config.proxy_pass:
            args.extend(["-proxyPass", self.config.proxy_pass])

        # Optional: folder (for local file testing)
        if self.config.folder:
            args.extend(["-folder", self.config.folder])

        # Optional: host
        if self.config.host:
            args.extend(["-host", self.config.host])

        return args

    async def start(self, timeout: int = 60) -> bool:
        """
        Start the local tunnel.
        Returns True if tunnel started successfully.
        """
        if self._started:
            logger.warning("Tunnel already started")
            return True

        # Ensure binary exists
        await self.ensure_binary()

        # Build command
        args = self._build_args()
        logger.info(f"Starting BrowserStack Local: {' '.join(args)}")

        # Start process
        try:
            self.process = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except Exception as e:
            logger.error(f"Failed to start process: {e}")
            return False

        # Wait for "You can now access" message
        start_time = time.time()
        success = False

        while time.time() - start_time < timeout:
            if self.process.poll() is not None:
                # Process died
                stdout, stderr = self.process.communicate()
                logger.error(f"Process exited early: {stdout} {stderr}")
                return False

            # Read stdout line by line
            line = self.process.stdout.readline()
            if line:
                logger.debug(f"BS Local: {line.strip()}")
                if "You can now access" in line or "Press Ctrl+C to exit" in line:
                    success = True
                    break

            await asyncio.sleep(0.1)

        if not success:
            # Try reading stderr
            stderr = self.process.stderr.read()
            if stderr:
                logger.error(f"BS Local stderr: {stderr}")
            self.stop()
            return False

        self._started = True
        logger.info("BrowserStack Local tunnel started successfully")
        return True

    def stop(self) -> bool:
        """Stop the local tunnel"""
        if not self._started or not self.process:
            return True

        logger.info("Stopping BrowserStack Local tunnel")

        try:
            if platform.system() == "Windows":
                self.process.terminate()
            else:
                self.process.send_signal(signal.SIGTERM)

            # Wait for graceful shutdown
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                logger.warning("Force killing BrowserStack Local")
                self.process.kill()
                self.process.wait()

            self._started = False
            logger.info("BrowserStack Local tunnel stopped")
            return True

        except Exception as e:
            logger.error(f"Error stopping tunnel: {e}")
            return False

    def is_running(self) -> bool:
        """Check if tunnel is running"""
        return self._started and self.process and self.process.poll() is None


# ============================================================================
# Context Manager for Easy Use
# ============================================================================

class LocalTunnel:
    """Async context manager for BrowserStack Local"""

    def __init__(self, config: LocalTunnelConfig = None):
        self.manager = LocalTunnelManager(config)

    async def __aenter__(self) -> LocalTunnelManager:
        await self.manager.start()
        return self.manager

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.manager.stop()


# ============================================================================
# Pytest Fixture Helper
# ============================================================================

async def start_local_tunnel(config: LocalTunnelConfig = None) -> LocalTunnelManager:
    """Start tunnel for pytest fixture (session-scoped)"""
    manager = LocalTunnelManager(config)
    await manager.start()
    return manager


async def stop_local_tunnel(manager: LocalTunnelManager):
    """Stop tunnel for pytest fixture teardown"""
    manager.stop()