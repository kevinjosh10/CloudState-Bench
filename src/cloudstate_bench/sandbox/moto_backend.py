"""Pure-Python local AWS sandbox powered by Moto server."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from cloudstate_bench.sandbox.base import AwsSandbox, SandboxConfig


def _find_free_port(host: str) -> int:
    """Bind an ephemeral socket to discover an available local TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


class MotoSandbox(AwsSandbox):
    """Isolated local AWS emulator running `moto.server` in a child process."""

    def __init__(
        self,
        config: SandboxConfig | None = None,
        log_path: Path | None = None,
    ) -> None:
        super().__init__(config)
        self._port = self.config.port or _find_free_port(self.config.host)
        self._process: subprocess.Popen[bytes] | None = None
        self._log_path = log_path
        self._log_file = None

    @property
    def endpoint_url(self) -> str:
        """Return the active Moto server HTTP endpoint URL."""
        if self.config.endpoint_url_override:
            return self.config.endpoint_url_override.rstrip("/")
        return f"http://{self.config.host}:{self._port}"

    def is_healthy(self) -> bool:
        """Check whether the Moto admin API responds with HTTP 200."""
        try:
            with urllib.request.urlopen(
                f"{self.endpoint_url}/moto-api/",
                timeout=1.5,
            ) as resp:
                return resp.status == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def start(self) -> MotoSandbox:
        """Launch `moto.server` and block until it passes health checks."""
        if self._process is not None and self._process.poll() is None:
            return self

        stdout_target = subprocess.DEVNULL
        if self._log_path is not None:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_file = self._log_path.open("wb")
            stdout_target = self._log_file

        cmd = [
            sys.executable,
            "-m",
            "moto.server",
            "-H",
            self.config.host,
            "-p",
            str(self._port),
        ]
        self._process = subprocess.Popen(
            cmd,
            stdout=stdout_target,
            stderr=subprocess.STDOUT,
        )

        deadline = time.monotonic() + self.config.startup_timeout_seconds
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                self.stop()
                raise RuntimeError(
                    f"Moto server exited prematurely with code {self._process.returncode}"
                )
            if self.is_healthy():
                return self
            time.sleep(0.15)

        self.stop()
        raise TimeoutError(
            f"Moto server did not become healthy within {self.config.startup_timeout_seconds}s"
        )

    def reset(self) -> None:
        """Reset all in-memory AWS state via Moto's `/moto-api/reset` endpoint."""
        req = urllib.request.Request(
            f"{self.endpoint_url}/moto-api/reset",
            method="POST",
            data=b"",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Failed to reset Moto sandbox: HTTP {resp.status}")

    def stop(self) -> None:
        """Terminate the Moto server subprocess and close any log handles."""
        if self._process is not None:
            if self._process.poll() is None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=5.0)
            self._process = None

        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None
