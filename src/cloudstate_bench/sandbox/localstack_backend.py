"""LocalStack AWS sandbox adapter for Docker and CI environments."""

from __future__ import annotations

import time
import urllib.error
import urllib.request

from cloudstate_bench.sandbox.base import AwsSandbox, SandboxConfig


class LocalStackSandbox(AwsSandbox):
    """Connects to an isolated LocalStack AWS endpoint (`/_localstack/health`)."""

    DEFAULT_PORT = 4566

    def __init__(self, config: SandboxConfig | None = None) -> None:
        super().__init__(config)
        self._port = self.config.port or self.DEFAULT_PORT

    @property
    def endpoint_url(self) -> str:
        """Return the LocalStack HTTP gateway endpoint URL."""
        if self.config.endpoint_url_override:
            return self.config.endpoint_url_override.rstrip("/")
        return f"http://{self.config.host}:{self._port}"

    def is_healthy(self) -> bool:
        """Verify LocalStack gateway readiness via `/_localstack/health`."""
        try:
            with urllib.request.urlopen(
                f"{self.endpoint_url}/_localstack/health",
                timeout=1.5,
            ) as resp:
                return resp.status == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def start(self) -> LocalStackSandbox:
        """Wait for LocalStack to pass health checks."""
        deadline = time.monotonic() + self.config.startup_timeout_seconds
        while time.monotonic() < deadline:
            if self.is_healthy():
                return self
            time.sleep(0.25)

        raise ConnectionError(
            f"LocalStack endpoint {self.endpoint_url} is not reachable after "
            f"{self.config.startup_timeout_seconds}s"
        )

    def reset(self) -> None:
        """Invoke LocalStack state reset endpoint if available."""
        req = urllib.request.Request(
            f"{self.endpoint_url}/_localstack/state/reset",
            method="POST",
            data=b"",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                if resp.status not in (200, 204):
                    raise RuntimeError(f"LocalStack reset failed: HTTP {resp.status}")
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LocalStack reset endpoint error: {exc}") from exc

    def stop(self) -> None:
        """No-op for externally managed LocalStack containers."""
        return None
