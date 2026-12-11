"""Live state from a Basalt server (https://github.com/jesdga95/basalt).

Basalt's web page gets its figures from one Server-Sent Events stream, `/api/state/stream`, which sends a
JSON snapshot about once a second. `BasaltFeed` follows that stream on a background thread and keeps the
newest snapshot, so the render loop can ask "is Basalt running, and what is it doing?" without blocking.

Configuration (environment variables):
    BASALT_URL            server address, default http://127.0.0.1:8080
    BASALT_API_KEY        the server's API key, or
    BASALT_API_KEY_FILE   a file holding it (read once at start)
With neither key set the feed stays off and the driver never enters Basalt mode.
"""

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("lcd_driver")

DEFAULT_URL = "http://127.0.0.1:8080"
STATE_PATH = "/api/state/stream"
STALE_AFTER_S = 5.0     # a snapshot older than this means Basalt stopped answering
RETRY_DELAY_S = 3.0     # wait between reconnect attempts while Basalt is down
READ_TIMEOUT_S = 15.0   # the stream sends at least one event a second while up

Snapshot = dict[str, Any]


def read_api_key() -> str | None:
    """Return the Basalt API key from BASALT_API_KEY or BASALT_API_KEY_FILE, else None."""
    key = os.environ.get("BASALT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("BASALT_API_KEY_FILE", "").strip()
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError as e:
        log.warning(f"Basalt key file {path} unreadable: {e}")
        return None


class BasaltFeed:
    """Follows Basalt's state stream on a daemon thread and keeps the newest snapshot."""

    def __init__(self, url: str, api_key: str) -> None:
        self._url: str = url.rstrip("/") + STATE_PATH
        self._key: str = api_key
        self._lock: threading.Lock = threading.Lock()
        self._snapshot: Snapshot | None = None
        self._received_at: float = 0.0
        self._was_up: bool = False

    def start(self) -> None:
        thread = threading.Thread(target=self._run, name="basalt-feed", daemon=True)
        thread.start()
        log.info(f"Basalt mode enabled: following {self._url}")

    def latest(self) -> Snapshot | None:
        """The newest snapshot, or None when Basalt has not answered for STALE_AFTER_S."""
        with self._lock:
            if self._snapshot is None or time.time() - self._received_at > STALE_AFTER_S:
                return None
            return self._snapshot

    def _store(self, snapshot: Snapshot) -> None:
        with self._lock:
            self._snapshot = snapshot
            self._received_at = time.time()

    def _run(self) -> None:
        while True:
            try:
                self._follow()
            except (urllib.error.URLError, OSError, ValueError) as e:
                if self._was_up:
                    log.info(f"Basalt stream ended ({e}); showing system stats")
                    self._was_up = False
                else:
                    log.debug(f"Basalt not reachable: {e}")
            time.sleep(RETRY_DELAY_S)

    def _follow(self) -> None:
        request = urllib.request.Request(
            self._url,
            headers={"Authorization": f"Bearer {self._key}", "Accept": "text/event-stream"},
        )
        with urllib.request.urlopen(request, timeout=READ_TIMEOUT_S) as response:
            data_lines: list[str] = []
            for raw in response:
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
                elif not line and data_lines:
                    self._handle_event("\n".join(data_lines))
                    data_lines = []

    def _handle_event(self, payload: str) -> None:
        try:
            parsed: object = json.loads(payload)
        except json.JSONDecodeError as e:
            log.debug(f"Basalt event not JSON: {e}")
            return
        if not isinstance(parsed, dict):
            return
        if not self._was_up:
            log.info("Basalt is up (Basalt mode while a model is loaded)")
            self._was_up = True
        self._store(parsed)  # pyright: ignore[reportUnknownArgumentType]


def feed_from_env() -> BasaltFeed | None:
    """A started BasaltFeed when a key is configured, else None (Basalt mode off)."""
    key = read_api_key()
    if key is None:
        log.info("Basalt mode off: set BASALT_API_KEY or BASALT_API_KEY_FILE to enable it")
        return None
    feed = BasaltFeed(os.environ.get("BASALT_URL", DEFAULT_URL), key)
    feed.start()
    return feed
