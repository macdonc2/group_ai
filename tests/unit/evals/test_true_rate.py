"""Correcting a grader's raw pass rate for its own errors, with an interval."""

from __future__ import annotations

import random

import pytest

from agent_system.evals.true_rate import corrected_rate

pytestmark = pytest.mark.unit


def pairs(kept: int, passes: int, caught: int, fails: int) -> list[tuple[bool, bool]]:
    """A test set: `kept` of `passes` good turns passed by the grader, `caught` of `fails` bad turns failed."""
    return ([(True, True)] * kept + [(True, False)] * (passes - kept)
            + [(False, False)] * caught + [(False, True)] * (fails - caught))


def test_a_perfect_grader_returns_the_raw_rate() -> None:
    out = corrected_rate(pairs(40, 40, 40, 40), raw_passed=83, raw_total=100, draws=500)
    assert out["usable"] is True
    assert (out["passes_good"], out["catches_failures"]) == (1.0, 1.0)
    assert out["corrected"] == out["raw_rate"] == 0.83
    assert out["clipped"] is False
    assert out["low"] < 0.83 < out["high"]     # 100 graded turns are a sample too
    assert 0.1 < out["high"] - out["low"] < 0.2


def test_the_interval_narrows_with_more_graded_turns() -> None:
    few = corrected_rate(pairs(40, 40, 40, 40), raw_passed=7, raw_total=10, draws=2000)
    many = corrected_rate(pairs(40, 40, 40, 40), raw_passed=7000, raw_total=10000, draws=2000)
    assert few["high"] - few["low"] > 0.4      # 7 of 10 says little, however good the grader
    assert many["high"] - many["low"] < 0.03


def test_a_grader_close_to_chance_gets_no_number_to_act_on() -> None:
    """Keeps 60% of passes, catches 50% of fails: over the bar on paper, under it in many resamples."""
    out = corrected_rate(pairs(12, 20, 10, 20), raw_passed=70, raw_total=100, draws=2000)
    assert out["usable"] is False
    assert "too close to chance" in out["reason"]
    assert out["clipped"] is True
    assert out["low"] is None


def test_the_worked_example_from_the_plan() -> None:
    """Passes 90 of 100 new turns; keeps 95% of real passes and catches 80% of real fails."""
    out = corrected_rate(pairs(38, 40, 32, 40), raw_passed=90, raw_total=100, draws=2000)
    assert (out["passes_good"], out["catches_failures"]) == (0.95, 0.8)
    assert out["corrected"] == pytest.approx(0.70 / 0.75, abs=1e-4)   # 0.933: the raw 90% understated it
    assert out["low"] <= out["corrected"] <= out["high"]
    assert out["high"] - out["low"] > 0.02                            # 80 labels leave real uncertainty


def test_a_weak_grader_still_recovers_a_known_true_rate() -> None:
    """Simulated traffic that truly passes 80% of the time, graded by a judge that keeps 85%
    of good turns and catches 70% of bad ones. The raw rate is far off; the corrected interval
    contains the truth."""
    rng = random.Random(7)

    def grade(good: bool) -> bool:
        return rng.random() < 0.85 if good else rng.random() >= 0.70

    live = [rng.random() < 0.80 for _ in range(4000)]
    raw_passed = sum(grade(good) for good in live)
    test = [(good, grade(good)) for good in [True] * 150 + [False] * 150]
    out = corrected_rate(test, raw_passed, len(live), draws=2000)
    assert abs(out["raw_rate"] - 0.80) > 0.04
    assert out["low"] <= 0.80 <= out["high"]
    assert abs(out["corrected"] - 0.80) < abs(out["raw_rate"] - 0.80)


def test_a_grader_no_better_than_chance_is_refused() -> None:
    out = corrected_rate(pairs(20, 40, 21, 40), raw_passed=50, raw_total=100)
    assert out["usable"] is False
    assert out["corrected"] is None
    assert out["low"] is None
    assert "no better than chance" in out["reason"]


def test_too_few_labels_of_either_class_is_refused() -> None:
    out = corrected_rate(pairs(30, 30, 4, 4), raw_passed=50, raw_total=100)
    assert out["usable"] is False
    assert "too few" in out["reason"]
    assert corrected_rate(pairs(10, 10, 10, 10), raw_passed=0, raw_total=0)["usable"] is False


def test_the_corrected_rate_stays_between_zero_and_one() -> None:
    assert corrected_rate(pairs(36, 40, 36, 40), raw_passed=100, raw_total=100, draws=200)["corrected"] == 1.0
    assert corrected_rate(pairs(36, 40, 36, 40), raw_passed=2, raw_total=100, draws=200)["corrected"] == 0.0


def test_the_same_inputs_give_the_same_interval() -> None:
    first = corrected_rate(pairs(35, 40, 30, 40), 70, 100, draws=1000)
    assert first == corrected_rate(pairs(35, 40, 30, 40), 70, 100, draws=1000)
