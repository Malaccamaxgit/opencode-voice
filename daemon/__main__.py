"""Entry point: python -m daemon [--port 8765] [--config-dir DIR] [--debug] [--log FILE]."""

from __future__ import annotations

import argparse
import faulthandler
import logging
import os
from pathlib import Path
from typing import TextIO

from .auth import AuthError
from .config import ConfigError, load_config, log_path
from .http_api import make_server
from .logs import configure_logging
from .service import VoiceService


def enable_crash_log(logger: logging.Logger, log_file: Path) -> TextIO | None:
    """Record native crash stack frames in voice-crash.log beside the daemon log."""
    crash_file = log_file.parent / "voice-crash.log"
    try:
        crash_file.parent.mkdir(parents=True, exist_ok=True)
        handle = crash_file.open("a", encoding="utf-8")
    except OSError as exc:
        logger.warning("cannot open crash log %s: %s", crash_file, exc)
        return None
    faulthandler.enable(file=handle, all_threads=True)
    return handle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="opencode local voice daemon")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--config-dir", type=str, default=None, help="directory holding config.json")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--log", type=str, default=None)
    args = parser.parse_args(argv)

    if args.config_dir:
        os.environ["OPENCODE_VOICE_CONFIG_DIR"] = str(Path(args.config_dir).expanduser().resolve())
    log_file = Path(args.log) if args.log else log_path()
    logger = configure_logging(log_file, debug=args.debug)
    crash_handle = enable_crash_log(logger, log_file)
    try:
        config = load_config()
    except ConfigError as exc:
        logger.error("stage=config_error %s", exc)
        return 2
    port = int(args.port or config.get("port") or 8765)
    logger.info("stage=start log=%s config_port=%s port=%s pid=%s", log_path(), config.get("port"), port, os.getpid())

    try:
        service = VoiceService(config, logger, port, background=False)
    except RuntimeError as exc:
        logger.error("cannot initialize voice service: %s", exc)
        return 1
    try:
        server = make_server(service, port)
    except OSError as exc:
        service.close(timeout=0.1)
        logger.error("cannot bind 127.0.0.1:%s: %s", port, exc)
        return 1
    except AuthError as exc:
        service.close(timeout=0.1)
        logger.error("cannot rotate the client token: %s", exc)
        return 1
    logger.info("listening http://127.0.0.1:%s", port)
    # Start loading only now. A daemon that lost the port race must not load models.
    service.start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        logger.info("interrupted")
    finally:
        service.close(timeout=2.0)
        server.server_close()
        if crash_handle is not None:
            faulthandler.disable()
            crash_handle.close()
        logger.info("daemon stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
