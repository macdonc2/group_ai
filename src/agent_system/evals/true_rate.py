"""From a grader's raw pass rate to an estimate of the true one, with an interval.

A grader (a code check or a model judge) is wrong in two ways: it fails some good turns and
passes some bad ones. Its raw pass rate over live traffic therefore differs from the true
rate. If a person has labelled a test set, both error rates are known and the raw rate can
be corrected for them (the Rogan-Gladen estimator):

    true rate = (raw + catches_failures - 1) / (passes_good + catches_failures - 1)

- `passes_good` is the share of turns a person passed that the grader also passed.
- `catches_failures` is the share of turns a person failed that the grader also failed.

Textbooks call these the true positive and true negative rates when "positive" means Pass.
This app's calibration code uses failure as its positive class, so the plain names are used
here and nowhere else needs translating.

The interval comes from resampling both inputs: the test set (which turns happened to be
labelled) and the graded turns (a raw rate from 100 turns is itself uncertain). A grader
with no errors on a small test set still gets a zero-width contribution from that side; the
labels cannot show an error rate they did not observe, so read "no errors in 10" as weak
evidence, not as a perfect grader.

The correction assumes the grader behaves on live turns as it did on the test set. Failures
written on purpose to fill a test set break that for `catches_failures`.

Pure and seeded, like `stats.py`: the same inputs always give the same numbers.
"""

from __future__ import annotations

import math
import random
from bisect import bisect_left
from collections.abc import Iterable
from typing import Any

MIN_SEPARATION = 0.05   # passes_good + catches_failures - 1 below this: no better than chance
MIN_PER_CLASS = 5       # human passes and human fails needed in the test set
MIN_KEPT_DRAWS = 0.8    # share of resamples that must still show a grader better than chance
DEFAULT_DRAWS = 20000


def _binomial_cdf(n: int, p: float) -> list[float]:
    """Cumulative chances of 0..n passes in n turns, for drawing a resampled raw count."""
    if p <= 0:
        return [1.0] * (n + 1)
    if p >= 1:
        return [0.0] * n + [1.0]
    log_p, log_q = math.log(p), math.log(1 - p)
    total, out = 0.0, []
    for k in range(n + 1):
        total += math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * log_p + (n - k) * log_q)
        out.append(total)
    return out


def _correct(raw: float, passes_good: float, catches_failures: float) -> float | None:
    separation = passes_good + catches_failures - 1
    if separation < MIN_SEPARATION:
        return None
    return min(1.0, max(0.0, (raw + catches_failures - 1) / separation))


def corrected_rate(test_pairs: Iterable[tuple[bool, bool]], raw_passed: int, raw_total: int,
                   draws: int = DEFAULT_DRAWS, seed: int = 0) -> dict[str, Any]:
    """The corrected pass rate and its 95% interval.

    `test_pairs` are `(person_passed, grader_passed)` for each labelled test turn.
    `raw_passed` of `raw_total` is what the grader said about unlabelled turns.

    `usable` is False, with a `reason`, when there are too few labels of either class, when
    the grader is no better than chance on them, or when more than a fifth of the resamples
    say so. Dividing by a separation near zero produces a confident-looking figure from noise.
    `clipped` is True when the formula left 0..1 and was cut back: read that as a bound.
    """
    pairs = [(bool(person), bool(grader)) for person, grader in test_pairs]
    passes = sum(1 for person, _ in pairs if person)
    fails = len(pairs) - passes
    kept = sum(1 for person, grader in pairs if person and grader)
    caught = sum(1 for person, grader in pairs if not person and not grader)
    out: dict[str, Any] = {
        "raw_passed": raw_passed, "raw_total": raw_total,
        "raw_rate": round(raw_passed / raw_total, 4) if raw_total > 0 else None,
        "test_passes": passes, "test_fails": fails,
        "passes_good": round(kept / passes, 4) if passes else None,
        "catches_failures": round(caught / fails, 4) if fails else None,
        "corrected": None, "clipped": False, "low": None, "high": None, "draws": 0, "usable": False, "reason": "",
    }
    if raw_total <= 0 or not 0 <= raw_passed <= raw_total:
        out["reason"] = "no graded turns to correct"
        return out
    if passes < MIN_PER_CLASS or fails < MIN_PER_CLASS:
        out["reason"] = (f"too few test labels: {passes} passed and {fails} failed, "
                         f"and at least {MIN_PER_CLASS} of each are needed")
        return out
    raw = raw_passed / raw_total
    corrected = _correct(raw, kept / passes, caught / fails)
    if corrected is None:
        out["reason"] = ("the grader is no better than chance on the test labels "
                         "(passes good + catches failures is under 1.05)")
        return out
    separation = kept / passes + caught / fails - 1
    unclipped = (raw + caught / fails - 1) / separation
    # clipped: the formula left 0..1, which means the grader's error rates on the test set do
    # not fit what it said about the graded turns. The number is a bound, not an estimate.
    out.update(corrected=round(corrected, 4), clipped=not -1e-9 <= unclipped <= 1 + 1e-9, usable=True)

    # Resample both inputs. Each draw picks len(pairs) labelled turns with replacement (a turn
    # is one of four kinds, so that is four counts) and a raw count from raw_total turns.
    rng = random.Random(seed)
    raw_cdf = _binomial_cdf(raw_total, raw)
    kinds = [kept, passes - kept, caught, fails - caught]
    estimates: list[float] = []
    for _ in range(max(draws, 0)):
        counts = [0, 0, 0, 0]
        for kind in rng.choices(range(4), weights=kinds, k=len(pairs)):
            counts[kind] += 1
        drawn_passes, drawn_fails = counts[0] + counts[1], counts[2] + counts[3]
        if not drawn_passes or not drawn_fails:
            continue
        drawn_raw = min(raw_total, bisect_left(raw_cdf, rng.random())) / raw_total
        estimate = _correct(drawn_raw, counts[0] / drawn_passes, counts[2] / drawn_fails)
        if estimate is not None:
            estimates.append(estimate)
    out["draws"] = len(estimates)
    if draws > 0 and len(estimates) < draws * MIN_KEPT_DRAWS:
        # the point estimate stands on a grader that a different draw of the same labels would
        # call chance, so it is not offered as a number to act on
        out.update(usable=False, reason=(
            f"the grader is too close to chance on this test set: {draws - len(estimates)} of {draws} "
            "resamples had a grader no better than chance"))
        return out
    if estimates:
        estimates.sort()
        last = len(estimates) - 1
        out["low"] = round(estimates[int(0.025 * last)], 4)
        out["high"] = round(estimates[min(last, int(0.975 * last + 0.5))], 4)
    return out
