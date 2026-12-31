import numpy as np
import pytest

from scripts import bench_echo as bench


class HistoryProcessor(bench.BaseFrameProcessor):
    """Output depends on the previous frame, so dropped or inserted samples show up."""

    def __init__(self):
        self.previous = np.zeros(self.frame_size, dtype=np.float32)

    def process_frame(self, near, far, echo=None):
        result = (near - 0.5 * self.previous).astype(np.float32)
        self.previous = np.asarray(near, dtype=np.float32).copy()
        return result


def frame_signal(count_frames=40, seed=91):
    rng = np.random.default_rng(seed)
    return rng.standard_normal(count_frames * bench.FRAME_SIZE).astype(np.float32) * 0.1


def test_whole_and_incremental_frame_processing_match_for_stateful_processor():
    near = frame_signal()
    far = frame_signal(seed=92)
    echo = frame_signal(seed=93)
    whole = HistoryProcessor().process_whole(near, far, echo)
    processor = HistoryProcessor()
    chunks = [
        processor.process_frame(
            near[start : start + bench.FRAME_SIZE],
            far[start : start + bench.FRAME_SIZE],
            echo[start : start + bench.FRAME_SIZE],
        )
        for start in range(0, len(near), bench.FRAME_SIZE)
    ]
    incremental = np.concatenate(chunks)
    assert np.allclose(whole, incremental, atol=1e-7)


def test_streaming_adapter_has_fixed_latency_and_no_midstream_gaps():
    near = frame_signal(count_frames=32)
    far = frame_signal(count_frames=32, seed=92)
    echo = frame_signal(count_frames=32, seed=93)
    size = 512
    stream = bench.StreamingFrameCanceller(HistoryProcessor())
    pieces = []
    for start in range(0, len(near), size):
        n = np.zeros(size, dtype=np.float32)
        f = np.zeros(size, dtype=np.float32)
        e = np.zeros(size, dtype=np.float32)
        take = min(size, len(near) - start)
        n[:take] = near[start : start + take]
        f[:take] = far[start : start + take]
        e[:take] = echo[start : start + take]
        pieces.append(stream.read(n, f, e, size))
    presented = np.concatenate(pieces)
    direct = HistoryProcessor().process_whole(near, far, echo)
    expected = np.concatenate([np.zeros(bench.FRAME_SIZE, dtype=np.float32), direct])[: len(near)]
    assert np.allclose(presented, expected, atol=1e-7)
    assert not np.any(presented[bench.FRAME_SIZE :] == 0.0)


def test_deliberately_broken_adapter_changes_the_result():
    near = frame_signal()
    far = frame_signal(seed=92)
    echo = frame_signal(seed=93)
    good = HistoryProcessor().process_whole(near, far, echo)
    broken_source = np.concatenate([near[:1], near[:-1]])
    broken = HistoryProcessor().process_whole(broken_source, far, echo)
    assert not np.allclose(good, broken, atol=1e-4)


def test_signal_controls_separate_echo_suppression_from_near_end_preservation():
    passthrough_echo, passthrough_near = bench.synthetic_echo_control("passthrough")
    oracle_echo, oracle_near = bench.synthetic_echo_control("oracle")
    silence_echo, silence_near = bench.synthetic_echo_control("silence")

    assert not passthrough_echo.passes
    assert passthrough_near.ratio_db == pytest.approx(0.0, abs=0.05)
    assert passthrough_near.correlation == pytest.approx(1.0, abs=1e-5)

    assert oracle_echo.passes
    assert oracle_echo.ready_ms is not None
    assert oracle_echo.lost_ms is None
    assert oracle_near.ratio_db == pytest.approx(0.0, abs=0.05)
    assert oracle_near.correlation == pytest.approx(1.0, abs=1e-5)

    # Zeros suppress echo on an echo-only signal. Only the near-end check rejects them.
    assert silence_echo.passes
    assert silence_near.ratio_db < -60.0
    assert silence_near.correlation < 0.01


def test_readiness_is_lost_when_cancellation_stops():
    rate = bench.RATE
    t = np.arange(rate * 8, dtype=np.float32) / rate
    far = np.zeros(rate * 8, dtype=np.float32)
    far[rate : rate * 7] = 0.08 * np.sin(2.0 * np.pi * 220.0 * t[: rate * 6])
    echo = np.zeros_like(far)
    echo[rate : rate * 7] = 0.03 * np.sin(2.0 * np.pi * 220.0 * t[: rate * 6])
    noise = np.random.default_rng(90).standard_normal(len(far)).astype(np.float32) * bench.NOISE_FLOOR
    mix = bench.Mix(
        near=echo + noise,
        far=far,
        echo=echo,
        command_target=np.zeros_like(far),
        noise=noise,
    )
    clean = mix.near.copy()
    clean[: rate * 4] = 0.0
    metrics = bench.echo_metrics(mix, clean)
    assert metrics.ready_ms is not None
    assert metrics.lost_ms is not None
    assert metrics.lost_ms >= 3000
    assert not metrics.passes


def test_gate_thresholds_reject_passthrough_and_silence_and_accept_oracle_counts():
    baseline = {f"trial-{index}" for index in range(11)}
    assert bench.near_gate_passes(baseline, baseline)
    assert not bench.near_gate_passes(set(list(baseline)[:10]), baseline)
    assert not bench.near_gate_passes(baseline, set(list(baseline)[:10]))
    assert bench.command_gate_passes(0, 9, 7, True)
    assert not bench.command_gate_passes(1, 12, 12, True)
    assert not bench.command_gate_passes(0, 8, 12, True)
    assert not bench.command_gate_passes(0, 12, 6, True)
    assert not bench.command_gate_passes(0, 12, 12, False)
    assert not bench.command_gate_passes(0, 0, 0, True)
    assert bench.zero_far_gate_passes(baseline, baseline)
    assert not bench.zero_far_gate_passes(set(list(baseline)[:10]), baseline)


def test_development_fixture_is_unchanged_and_heldout_fixture_is_fixed():
    assert bench.DEVELOPMENT_PATH.delay_ms == 60
    assert bench.DEVELOPMENT_PATH.tail_delay_ms == 5
    assert bench.DEVELOPMENT_PATH.tail_level == 0.25
    assert bench.DEVELOPMENT_PATH.tail_ms == 30.0
    assert bench.DEVELOPMENT_PATH.echo_rms == 0.03
    reference = np.random.default_rng(4).standard_normal(bench.RATE * 2).astype(np.float32) * 0.05
    first = bench.make_echo(reference, np.random.default_rng(1))
    second = bench.make_echo(reference, np.random.default_rng(1))
    assert np.array_equal(first, second)
    assert bench.rms(first) == pytest.approx(bench.ECHO_RMS, rel=1e-3)
    heldout = []
    for index, path in enumerate(bench.HELDOUT_PATHS):
        echo = bench.make_echo(reference, np.random.default_rng(4100 + index), path=path)
        assert bench.rms(echo) == pytest.approx(path.echo_rms, rel=2e-2)
        assert not np.array_equal(echo, first)
        heldout.append(echo)
    assert np.round(float(np.max(np.abs(heldout[0][:50]))), 6) == 0.0
    assert bench.HELDOUT_PATHS[0].drift_ppm == 120.0
    assert bench.HELDOUT_PATHS[1].latency_step_ms == 25
