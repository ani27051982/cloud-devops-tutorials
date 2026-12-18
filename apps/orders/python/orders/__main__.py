"""Entry point: ``python -m orders``. Serves with uvicorn and drains on SIGTERM like the Go version.

Author: Animesh Kumar Dubey

uvicorn's own signal handling stops at once and then re-raises SIGTERM after
shutdown, so the process would end with 143 and without a drain. This module
installs its own handlers instead: readiness turns 503, the service keeps
serving for DRAIN_DELAY_SECONDS, then uvicorn stops accepting connections and
waits up to SHUTDOWN_GRACE_SECONDS for in-flight requests. Exit 0 when all
finished, 1 when the grace period cut requests off.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import signal
import sys
from datetime import datetime, timezone

import uvicorn

from .app import State, create_app
from .config import Config
from .store import MemoryStore


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the same keys as Go's slog: time, level, msg, then fields."""

    def __init__(self, version: str) -> None:
        super().__init__()
        self.version = version

    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, timezone.utc).isoformat().replace("+00:00", "Z"),
               "level": record.levelname.replace("WARNING", "WARN"), "msg": record.getMessage(),
               "service": "orders", "version": self.version, **getattr(record, "fields", {})}
        return json.dumps(out, separators=(",", ":"))


class Server(uvicorn.Server):
    def capture_signals(self):
        return contextlib.nullcontext()  # signals are handled in serve() below


async def serve(cfg: Config, state: State, log: logging.Logger) -> int:
    store = MemoryStore()
    if cfg.database_url:
        log.warning("DATABASE_URL is set but the Python version keeps orders in memory")
    app = create_app(cfg, store, state, log)
    server = Server(uvicorn.Config(app, host="0.0.0.0", port=cfg.port, log_config=None, access_log=False,
                                   lifespan="off", server_header=False,
                                   timeout_graceful_shutdown=cfg.shutdown_grace))
    loop = asyncio.get_running_loop()
    stop: asyncio.Future[signal.Signals] = loop.create_future()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: stop.done() or stop.set_result(s))

    def mark_started() -> None:
        state.started = True
        log.info("ready", extra={"fields": {"startupDelaySeconds": cfg.startup_delay}})

    loop.call_later(cfg.startup_delay, mark_started)
    log.info("listening", extra={"fields": {"port": cfg.port, "store": store.kind}})
    serving = asyncio.ensure_future(server.serve())
    await asyncio.wait({serving, stop}, return_when=asyncio.FIRST_COMPLETED)
    if not stop.done():
        log.error("server failed")
        return 1

    # Graceful shutdown, in the order Kubernetes expects (same steps as the Go version).
    log.info("shutdown started", extra={"fields": {"signal": stop.result().name, "inflight": state.inflight}})
    state.draining = True
    await asyncio.sleep(cfg.drain_delay)
    server.should_exit = True
    await serving
    if state.cancelled:
        log.error("shutdown timed out", extra={"fields": {"cancelled": state.cancelled}})
        return 1
    log.info("shutdown complete", extra={"fields": {"served": state.served}})
    return 0


def main() -> int:
    cfg = Config.from_env()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(cfg.version))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    return asyncio.run(serve(cfg, State(), logging.getLogger("orders")))


if __name__ == "__main__":
    sys.exit(main())
