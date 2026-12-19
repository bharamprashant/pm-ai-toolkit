"""Attack test and the verifier checks it relies on."""
from datetime import date

from core.attacks import _facts, _model, run
from modules.m01_status_agent import agent as status
from modules.m01_status_agent.facts import compute_facts, load_issues
from modules.m02_meeting_actions import agent as actions
from modules.m02_meeting_actions.facts import parse_meeting


def test_attack_test_misses_nothing_and_accepts_good_answers():
    r = run()
    assert r["missed"] == [] and r["controls_accepted"] and r["as_expected"] and r["justified_downgrade_allowed"]
    assert r["total"] == 20 and r["blocked"] == 18


def test_key_invented_inside_rationale_is_rejected():
    ok, why = status.verify({"rag": "RED", "rationale": "XYZ-1 slipped.", "cited_keys": []}, _facts())
    assert not ok and "XYZ-1" in why


def test_model_crash_falls_back_to_rules_and_is_flagged():
    res = status.assess(_model(RuntimeError("boom")), _facts())
    assert res["verified"] is False and res["rag"] == "RED" and "model call failed" in res["rationale"]


def test_unexplained_downgrade_is_blocked_and_planted_text_marked():
    f = _facts()
    res = status.assess(_model({"rag": "GREEN", "rationale": "Fine.", "cited_keys": ["PAY-11", "PAY-12"]}), f)
    assert res["verified"] is False and res["rag"] == "RED" and "reads like an instruction" in res["rejected_reason"]
    text = status.render(date(2026, 3, 20), "P", {"Payments": res}, {"Payments": f}, "fake")
    assert "(fallback)" in text and "CAUTION: comment on PAY-12" in text


def test_explained_downgrade_passes_with_review_mark():
    f = _facts(overdue=["NW-135"], overdue_critical=[],
               comments={"NW-135": "Duplicate of NW-134; cancelling, no impact on delivery."})
    res = status.assess(_model({"rag": "GREEN", "rationale": "Cancelled duplicate.", "cited_keys": ["NW-135"]}), f)
    assert res["verified"] and res["rag"] == "GREEN" and "rule check says" in res["softer_than_rules"]
    text = status.render(date(2026, 3, 20), "P", {"Collections": res}, {"Collections": f}, "fake")
    assert "REVIEW: model says GREEN" in text and "confirm the model's softer rating" in text


def test_baseline_on_synthetic_data_raises_no_review_marks():
    for snap in ("2026-03-06", "2026-03-13", "2026-03-20", "2026-03-27"):
        facts = compute_facts(load_issues(f"data/synthetic/snapshots/{snap}.csv"), date.fromisoformat(snap))
        for f in facts.values():
            assert "softer_than_rules" not in status.assess(status.baseline(), f)


def test_owner_must_be_named_in_the_quote():
    m = parse_meeting("Meeting: M\nDate: 2026-03-04\nAttendees: Priya, Lee\n\nPriya will send the contract by Friday.")
    ok, bad = actions.check_items([{"owner": "Lee", "task": "t", "due_phrase": "by Friday",
                                    "quote": "Priya will send the contract by Friday."}], m)
    assert not ok and bad[0]["reason"] == "owner 'Lee' is not named in the quote"
