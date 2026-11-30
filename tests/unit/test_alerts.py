"""Alert rules over recent chat turns."""

import pytest

from agent_system.application.services.alerts import Thresholds, TurnStat, evaluate

pytestmark = pytest.mark.unit

def ok(ms: float = 8000, cost: float = 0.05) -> TurnStat:
    return TurnStat(total_ms=ms, input_tokens=9000, cost_usd=cost, error=None)


def failed(how: str = "error") -> TurnStat:
    return TurnStat(total_ms=3000, input_tokens=4000, cost_usd=0.02, error=how)


DEAD = TurnStat(total_ms=900, input_tokens=0, cost_usd=None, error=None)


def codes(turns, spend_day=0.0, t=None):
    return [a.code for a in evaluate(turns, spend_day, t or Thresholds())]


# --- the rules -------------------------------------------------------------


def test_a_quiet_or_healthy_hour_raises_nothing():
    assert codes([]) == []
    assert codes([ok() for _ in range(12)]) == []


def test_one_bad_turn_is_not_an_alert_in_a_single_user_app():
    assert codes([failed()]) == []                       # 100% of one turn
    assert codes([failed(), failed(), ok()]) == []       # two failures: still below the minimum


def test_several_failed_turns_that_are_a_real_share_do_alert():
    alerts = evaluate([failed("timeout"), failed("step_limit"), failed("RuntimeError"), ok(), ok()], 0.0)
    assert [a.code for a in alerts] == ["turn_failures"]
    assert alerts[0].detail == {"failed_turns": 3, "turns": 5, "outcomes": {"timeout": 1, "step_limit": 1, "error": 1}}
    assert codes([failed(), failed(), failed()] + [ok()] * 20) == []     # three in twenty-three is not a pattern


def test_turns_with_no_model_tokens_mean_the_model_cannot_be_reached():
    # What ran out of credits looks like: the API answers, the turn "completes", no tokens were used.
    assert codes([DEAD, DEAD, ok()]) == ["model_unreachable"]
    assert codes([DEAD, ok(), ok()]) == []               # one could be a cancelled request
    assert codes([DEAD, DEAD]) == ["model_unreachable"]  # and it is not double-counted as a failure


def test_slow_turns_alert_on_the_p95_of_turns_that_succeeded():
    assert codes([ok(ms=150_000), ok(ms=160_000), ok(ms=140_000)]) == ["slow_turns"]
    assert codes([ok(ms=150_000), ok(ms=160_000)]) == []                 # too few to call it
    assert codes([ok(), ok(), ok(), ok(ms=200_000)] + [ok()] * 30) == []  # one slow turn among many


def test_spend_alerts_for_the_hour_and_the_day_and_can_be_switched_off():
    pricey = [ok(cost=2.0) for _ in range(3)]                             # $6 in the hour
    assert codes(pricey) == ["spend_hour"]
    assert codes([ok()], spend_day=25.0) == ["spend_day"]
    assert codes(pricey, spend_day=25.0, t=Thresholds(spend_hour_usd=0, spend_day_usd=0)) == []


def test_public_summaries_carry_no_numbers():
    for alert in evaluate([ok(cost=9.0), DEAD, DEAD, failed(), failed(), failed()], 99.0):
        assert not any(ch.isdigit() for ch in alert.summary.replace("24 hours", "")), alert.summary


# --- the provider said why -------------------------------------------------


def refused(cause: str, tokens: int = 0) -> TurnStat:
    return TurnStat(total_ms=1500, input_tokens=tokens, cost_usd=None, error="error", cause=cause)


def test_the_credit_outage_of_26_november_alerts_now():
    """What production recorded that evening: a good pitch, a pitch that ran out of credits
    part-way (it had used tokens), one that never got a token, then a good one after the top-up.
    Neither count-based rule reached its minimum, so nothing fired."""
    that_hour = [ok(), refused("no_credits", tokens=3960), refused("no_credits"), ok()]
    assert codes(that_hour) == ["no_credits"]
    assert codes([ok(), failed(), DEAD, ok()]) == []       # the same hour without the cause recorded


def test_one_refused_turn_is_enough_and_is_not_reported_twice():
    assert codes([refused("no_credits")]) == ["no_credits"]
    assert codes([refused("key_rejected"), refused("key_rejected")]) == ["key_rejected"]   # not also model_unreachable
    assert codes([refused("no_credits", 4000)] * 4) == ["no_credits"]                      # not also turn_failures


def test_a_rate_limit_or_provider_outage_still_needs_a_pattern():
    assert codes([refused("rate_limited", 4000), ok(), ok()]) == []
    assert codes([refused("provider_down", 4000)] * 3 + [ok()]) == ["turn_failures"]
