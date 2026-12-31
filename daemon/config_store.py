"""Configuration save and transaction operations for the voice service."""

from __future__ import annotations

import logging
import threading
from copy import deepcopy
from typing import Any, ContextManager, Protocol, runtime_checkable

from .config import (
    PATCHABLE_KEYS,
    STARTUP_ONLY_KEYS,
    apply_patch,
    check_engine_languages,
    choices_text,
    load_config,
    normalize_config,
    save_config,
    startup_setting_spec,
)


@runtime_checkable
class ConfigHost(Protocol):
    """What ConfigStore needs from the service that owns the live config."""

    config: dict[str, Any]
    startup_port: int
    logger: logging.Logger
    settings_lock: threading.RLock

    def request_slot(self) -> ContextManager[None]: ...
    def validate_config_languages(self, cfg: dict[str, Any]) -> None: ...
    def apply_live_config(self) -> None: ...


def _check_candidate_languages(host: ConfigHost, candidate: dict[str, Any]) -> None:
    check_engine_languages(candidate)
    running = dict(candidate)
    for key in ("sttEngine", "ttsEngine"):
        if key in host.config:
            running[key] = host.config[key]
    check_engine_languages(running)


class ConfigStore:
    """Handle config persistence while the service keeps ownership of the live config."""

    def __init__(self, host: ConfigHost):
        self._host = host

    def persist_startup_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Persist startup-only settings for the next daemon start without applying them live."""
        if not isinstance(patch, dict):
            raise ValueError("startup config patch must be an object")
        unknown = [key for key in patch if key not in STARTUP_ONLY_KEYS]
        if unknown:
            raise ValueError(f"only startup-only keys are accepted here: {', '.join(STARTUP_ONLY_KEYS)}")
        host = self._host
        with host.request_slot():
            with host.settings_lock:
                current_file = load_config()
                candidate = {**current_file, **patch}
                saved = normalize_config(candidate)
                for key, value in patch.items():
                    if key == "port":
                        try:
                            normalized_value = int(value)
                        except (TypeError, ValueError) as exc:
                            raise ValueError("port must be an integer") from exc
                        if saved["port"] != normalized_value:
                            raise ValueError("port must be between 1024 and 65535")
                    else:
                        spec = startup_setting_spec(key)
                        if spec is None:
                            continue
                        if spec.choices:
                            text = str(value).strip().lower()
                            if saved[key] != text:
                                raise ValueError(f"invalid {key}; expected {choices_text(spec.choices)}")
                        else:
                            text = str(value).strip()
                            if not text or saved[key] != text:
                                raise ValueError(f"invalid {key}; expected a non-empty model name")
                _check_candidate_languages(host, saved)
                saved = save_config(saved)
                restart_required = any(saved.get(key) != current_file.get(key) for key in patch)
                return {"config": saved, "restart_required": restart_required}

    def apply_config_transaction(self, live_patch: Any, startup_patch: Any) -> dict[str, Any]:
        """Validate and persist one approved setup patch, then apply only its live values."""
        if not isinstance(live_patch, dict) or not isinstance(startup_patch, dict):
            raise ValueError("live and startup patches must be objects")
        unknown_live = [key for key in live_patch if key not in PATCHABLE_KEYS]
        if unknown_live:
            raise ValueError(f"unknown live setting: {', '.join(unknown_live)}")
        unknown_startup = [key for key in startup_patch if key not in STARTUP_ONLY_KEYS]
        if unknown_startup:
            raise ValueError(f"unknown startup setting: {', '.join(unknown_startup)}")
        host = self._host
        with host.request_slot():
            with host.settings_lock:
                current = load_config()
                candidate = deepcopy(current)
                for key, value in {**live_patch, **startup_patch}.items():
                    normalized = normalize_config({**current, key: value})[key]
                    if isinstance(value, bool) != isinstance(normalized, bool) or normalized != value:
                        raise ValueError(f"invalid {key}")
                    candidate[key] = normalized
                _check_candidate_languages(host, candidate)
                host.validate_config_languages(candidate)
                saved = save_config(candidate)
                running = {**host.config}
                for key in live_patch:
                    running[key] = saved[key]
                for key in STARTUP_ONLY_KEYS:
                    if key in host.config:
                        running[key] = host.config[key]
                running["port"] = host.startup_port
                host.config = normalize_config(running)
                host.apply_live_config()
                restart_required = any(saved.get(key) != current.get(key) for key in startup_patch)
                host.logger.info(
                    "config transaction live=%s startup=%s",
                    ",".join(sorted(live_patch)) or "none",
                    ",".join(sorted(startup_patch)) or "none",
                )
                return {"config": saved, "restart_required": restart_required}

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise ValueError("config patch must be an object")
        host = self._host
        with host.request_slot():
            with host.settings_lock:
                current = load_config()
                for key in STARTUP_ONLY_KEYS:
                    if key not in patch:
                        continue
                    candidate = dict(current)
                    candidate[key] = patch[key]
                    if normalize_config(candidate)[key] != current[key]:
                        raise ValueError(f"{key} is startup-only; edit config.json and restart the daemon")
                candidate = normalize_config({**current, **{key: patch[key] for key in PATCHABLE_KEYS if key in patch}})
                _check_candidate_languages(host, candidate)
                host.validate_config_languages(candidate)
                updated = apply_patch(current, patch)
                # Keep the values this process actually started with for startup-only keys.
                running_startup = {key: host.config.get(key) for key in STARTUP_ONLY_KEYS if key in host.config}
                host.config = {**updated, **running_startup}
                host.config["port"] = host.startup_port
            # One assignment. Do not wait for speech that is playing now.
            host.apply_live_config()
            host.logger.info("config updated keys=%s", ",".join(sorted(k for k in patch if k in updated)) or "none")
            result = host.get_config()
        return result
