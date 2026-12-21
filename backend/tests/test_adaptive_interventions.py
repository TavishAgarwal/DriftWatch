"""The comparison path must honour adaptive_interventions.

It did not. The flag was read only in the streaming run path, while
``/driftwatch/compare`` calls ``_run_driftwatch_sync`` for both of its arms, so
a comparison that toggled the flag ran the same condition twice and reported
the difference between two identical runs. These tests fail if that returns.
"""

import asyncio

import pytest

from backend.api.routes.driftwatch import (
    DriftwatchRequest,
    _adaptive_overrides,
    _run_driftwatch_sync,
)
import backend.api.routes.driftwatch as dw


BASE = dict(model_backend="rule_based", population_size=60, timesteps=14,
            difficulty=0.5, seed=42, spot_check_rate=0.0)


class _HighRisk:
    """Stands in for the collapse predictor and always says collapse is near."""

    def predict_proba(self, features):
        return [[0.1, 0.9]]


def test_rule_does_nothing_when_the_flag_is_off():
    req = DriftwatchRequest(**BASE, adaptive_interventions=False)
    assert _adaptive_overrides(req, 0.95, False) == (req.spot_check_rate, False)


def test_rule_raises_the_levels_when_the_flag_is_on():
    req = DriftwatchRequest(**BASE, adaptive_interventions=True)
    assert _adaptive_overrides(req, 0.95, False) == (0.5, True)
    assert _adaptive_overrides(req, 0.6, False) == (0.2, False)
    assert _adaptive_overrides(req, 0.1, False) == (req.spot_check_rate, False)


def test_rule_never_lowers_a_rate_the_caller_asked_for():
    req = DriftwatchRequest(**dict(BASE, spot_check_rate=0.7),
                            adaptive_interventions=True)
    rate, _ = _adaptive_overrides(req, 0.95, False)
    assert rate == 0.7


def test_the_comparison_path_reads_the_flag(monkeypatch):
    """End to end: with a predictor in place, flipping the flag must change the
    run. This is the assertion whose absence let the bug through."""
    monkeypatch.setattr(dw, "_load_collapse_predictor", lambda: _HighRisk())

    off = asyncio.run(_run_driftwatch_sync(
        DriftwatchRequest(**BASE, adaptive_interventions=False)))
    on = asyncio.run(_run_driftwatch_sync(
        DriftwatchRequest(**BASE, adaptive_interventions=True)))

    assert (off.final_silent_error_rate, off.total_silent_errors) != \
           (on.final_silent_error_rate, on.total_silent_errors)


def test_a_predictor_that_will_not_load_is_not_fatal(monkeypatch, tmp_path):
    """An unloadable pickle should cost the run its risk scores, not the run."""
    bad = tmp_path / "collapse_predictor.pkl"
    bad.write_bytes(b"not a pickle")
    monkeypatch.setattr(dw.os.path, "exists", lambda p: True)
    monkeypatch.setattr(dw, "open", lambda *a, **k: open(bad, "rb"), raising=False)
    with pytest.warns(RuntimeWarning):
        assert dw._load_collapse_predictor() is None
