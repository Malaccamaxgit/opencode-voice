import logging

from daemon import service as service_mod
from daemon import session_lock
from daemon.config import normalize_config


def test_lock_state_maps_windows_session_flags(monkeypatch):
    monkeypatch.setattr(session_lock, "_query_session_flags", lambda: 0)
    assert session_lock.lock_state() == (True, "")
    monkeypatch.setattr(session_lock, "_query_session_flags", lambda: 1)
    assert session_lock.lock_state() == (False, "")
    monkeypatch.setattr(session_lock, "_query_session_flags", lambda: None)
    locked, error = session_lock.lock_state()
    assert locked is None and error
    monkeypatch.setattr(session_lock, "_query_session_flags", lambda: 7)
    locked, error = session_lock.lock_state()
    assert locked is None and "7" in error


def test_health_reports_lock_state_and_warns_once_when_unavailable(monkeypatch):
    messages = []

    class Capture(logging.Handler):
        def emit(self, record):
            messages.append(record.getMessage())

    logger = logging.getLogger("voice-lock-test")
    logger.handlers.clear()
    logger.addHandler(Capture())
    logger.setLevel(logging.WARNING)
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)
    monkeypatch.setattr(service_mod.session_lock, "lock_state", lambda: (True, ""))
    assert svc.health()["workstation_locked"] is True
    monkeypatch.setattr(service_mod.session_lock, "lock_state", lambda: (False, ""))
    assert svc.health()["workstation_locked"] is False
    monkeypatch.setattr(service_mod.session_lock, "lock_state", lambda: (None, "unavailable"))
    assert svc.health()["workstation_locked"] is False
    assert svc.health()["workstation_locked"] is False
    assert len([m for m in messages if "workstation lock query failed" in m]) == 1
