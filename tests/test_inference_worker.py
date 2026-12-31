import threading
import time

import pytest

from daemon.inference_worker import ChildInference, WorkerTimeoutError

FACTORY = "tests.worker_children:FakeWorkerRuntime"


def make_worker(config=None, log=None, timeout=2.0):
    sink = log.append if isinstance(log, list) else log
    return ChildInference(
        FACTORY,
        ("load_count", "config_value", "pid", "echo", "slow_echo", "sleep", "fail"),
        config or {},
        sink,
        timeout=timeout,
        load_timeout=10.0,
    )


def test_worker_timeout_kills_process_and_next_call_uses_a_fresh_pid():
    worker = make_worker(timeout=0.15)
    try:
        pid, value = worker.call("echo", {"value": "first"})
        assert value == "first"
        with pytest.raises(WorkerTimeoutError):
            worker.call("sleep", {"seconds": 2.0})
        assert worker.pid is None
        new_pid, value = worker.call("echo", {"value": "second"})
        assert value == "second"
        assert new_pid != pid
    finally:
        worker.close()


def test_worker_reports_child_errors_without_killing_the_interface():
    from daemon.errors import InferenceOperationError

    worker = make_worker(timeout=2.0)
    try:
        with pytest.raises(InferenceOperationError, match="unknown worker method"):
            worker.call("missing")
        _, value = worker.call("echo", {"value": "alive"})
        assert value == "alive"
    finally:
        worker.close()


def test_isolated_tts_engine_reads_metadata_from_the_snapshot():
    from daemon.config import normalize_config
    from daemon.inference_worker import IsolatedTtsEngine

    class FakeIsolatedTts(IsolatedTtsEngine):
        FACTORY = "tests.worker_children:FakeWorkerRuntime"

    cfg = normalize_config({"languages": ["fr", "en"]})
    cfg["describe"] = {"engine": "phonon", "mode": "dedicated", "languages": ["fr", "en"]}
    tts = FakeIsolatedTts(cfg, lambda _: None)
    try:
        tts.load()
        assert tts.engine == "phonon"
        assert tts.languages() == ["fr", "en"]
    finally:
        tts.close()


def test_isolated_runtime_reports_empty_device_and_compute_before_the_first_snapshot():
    from daemon.inference_worker import IsolatedSttRuntime

    proxy = IsolatedSttRuntime({"sttEngine": "whisper"}, lambda _: None)
    try:
        assert proxy.device == ""
        assert proxy.compute_type == ""
        assert proxy.warning is None
        described = proxy.describe()
        assert described["device"] == ""
        assert described["compute"] == ""
        assert described["warning"] is None
    finally:
        proxy.close()


def test_isolated_tts_reports_tts_engine_before_the_first_snapshot():
    from daemon.inference_worker import IsolatedTtsEngine

    tts = IsolatedTtsEngine({"sttEngine": "whisper"}, lambda _: None)
    try:
        assert tts.engine == "phonon"
    finally:
        tts.close()


def test_isolated_tts_languages_follow_the_current_config_before_synthesis():
    from daemon.config import normalize_config
    from daemon.inference_worker import IsolatedTtsEngine

    class FakeIsolatedTts(IsolatedTtsEngine):
        FACTORY = "tests.worker_children:FakeWorkerRuntime"

    cfg = normalize_config({"languages": ["fr"]})
    cfg["describe"] = {"engine": "phonon", "mode": "dedicated", "languages": ["fr"]}
    tts = FakeIsolatedTts(cfg, lambda _: None)
    try:
        tts.load()
        assert tts.languages() == ["fr"]
        tts.config = {**tts.config, "languages": ["fr", "en"]}
        assert tts.languages() == ["fr", "en"]
        assert set(tts.voices_by_language()) == {"fr", "en"}
        assert set(tts.defaults()) == {"fr", "en"}
    finally:
        tts.close()


def test_isolated_stt_capabilities_default_fail_closed_before_snapshot_and_when_fields_are_missing():
    from daemon.config import normalize_config
    from daemon.inference_worker import IsolatedSttRuntime

    class FakeStt(IsolatedSttRuntime):
        FACTORY = "tests.worker_children:FakeWorkerRuntime"

    proxy = FakeStt(normalize_config({"sttEngine": "whisper"}), lambda _: None)
    try:
        before = proxy.capabilities()
        assert before.requires_readback is True
        assert before.has_word_confidence is False
    finally:
        proxy.close()

    cfg = normalize_config({"sttEngine": "whisper"})
    cfg["describe"] = {"engine": "fake", "device": "cpu", "compute": "fake"}
    partial = FakeStt(cfg, lambda _: None)
    try:
        partial.load()
        caps = partial.capabilities()
        assert caps.requires_readback is True
        assert caps.has_word_confidence is False
    finally:
        partial.close()


def test_inference_worker_has_no_whisper_names_or_thresholds():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "daemon" / "inference_worker.py").read_text(encoding="utf-8")
    assert "whisper" not in source.lower()
    assert "WHISPER_CONFIDENCE" not in source


def test_isolated_stt_runtime_replaces_the_whisper_proxy_name():
    from daemon import inference_worker

    assert hasattr(inference_worker, "IsolatedSttRuntime")
    assert not hasattr(inference_worker, "IsolatedWhisperRuntime")


def test_config_change_reaches_a_real_child():
    worker = make_worker({"name": "one"})
    try:
        assert worker.call("config_value") == {"name": "one"}
        worker.set_config({"name": "two"})
        assert worker.call("config_value") == {"name": "two"}
    finally:
        worker.close()


def test_respawned_child_gets_the_newest_config():
    worker = make_worker({"name": "one"}, timeout=0.1)
    try:
        assert worker.call("config_value") == {"name": "one"}
        with pytest.raises(WorkerTimeoutError):
            worker.call("sleep", {"seconds": 2.0})
        worker.set_config({"name": "two"})
        assert worker.call("config_value") == {"name": "two"}
    finally:
        worker.close()


def test_one_start_sends_one_load():
    logs = []
    worker = make_worker({"name": "one"}, log=logs)
    try:
        worker.load()
        worker.load()
        assert worker.call("load_count") == 1
        assert sum(line.startswith("loaded") for line in logs) == 1
    finally:
        worker.close()


def test_child_log_line_reaches_the_parent_log_function():
    logs = []
    worker = make_worker({"name": "one"}, log=logs)
    try:
        worker.load()
        assert any("loaded one" in line for line in logs)
        worker.set_config({"name": "two"})
        worker.call("config_value")
        assert any("reconfigured two" in line for line in logs)
    finally:
        worker.close()


def test_operation_error_keeps_the_same_process_and_is_not_a_worker_error():
    from daemon.errors import InferenceOperationError, InferenceWorkerError

    worker = make_worker(timeout=2.0)
    try:
        pid = worker.call("pid")
        with pytest.raises(InferenceOperationError, match="boom"):
            worker.call("fail", {"message": "boom"})
        assert not isinstance(InferenceOperationError("boom"), InferenceWorkerError)
        assert worker.call("pid") == pid
    finally:
        worker.close()


def test_close_during_a_request_returns_within_five_seconds_and_raises():
    from daemon.errors import InferenceWorkerError

    started = threading.Event()
    logs = []

    def log(line):
        logs.append(line)
        if line == "sleeping":
            started.set()

    worker = make_worker({}, log=log)
    outcome = {}

    def request():
        try:
            worker.call("sleep", {"seconds": 30.0}, timeout=30.0)
        except Exception as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=request, daemon=True)
    thread.start()
    try:
        assert started.wait(5)
        began = time.monotonic()
        worker.close()
        elapsed = time.monotonic() - began
        assert elapsed < 5.0
        thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert isinstance(outcome.get("error"), InferenceWorkerError)
        with pytest.raises(InferenceWorkerError):
            worker.call("pid")
    finally:
        worker.close()


def test_two_threads_calling_at_once_each_get_their_own_reply():
    started = threading.Event()
    logs = []

    def log(line):
        logs.append(line)
        if line == "echo start first":
            started.set()

    worker = make_worker({}, log=log, timeout=5.0)
    results = {}
    errors = []
    try:
        first = threading.Thread(
            target=lambda: results.setdefault("first", worker.call("slow_echo", {"value": "first", "delay": 0.4}))
        )
        second = threading.Thread(
            target=lambda: results.setdefault("second", worker.call("slow_echo", {"value": "second", "delay": 0.0}))
        )
        first.start()
        assert started.wait(3)
        second.start()
        first.join(timeout=5)
        second.join(timeout=5)
        assert errors == []
        assert results["first"][1] == "first"
        assert results["second"][1] == "second"
    finally:
        worker.close()
