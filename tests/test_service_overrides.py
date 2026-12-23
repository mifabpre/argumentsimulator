"""services.overrides and how the briefing build respects fixed fields."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.errors import InvalidInput
from src.llm.fake import FakeRuntime
from src.services import briefing as briefing_service
from src.services import overrides as ov


def reply(stance: str = "en contra", confidence: int = 33, opinion: str = "Opinión del modelo.") -> str:
    return json.dumps({"opinion": opinion, "initial_stance": stance, "initial_confidence": confidence})


def test_override_for_an_agent_outside_the_situation_is_refused(make_v2: Any) -> None:
    make_v2("s")
    with pytest.raises(InvalidInput):
        ov.set_override("s", "marcus-vale", stance="a favor")


@pytest.mark.parametrize(
    "kwargs",
    [{"stance": "quizás"}, {"confidence": 101}, {"confidence": -1}, {"confidence": True}, {"opinion": " "}, {}],
)
def test_invalid_override_values_are_refused_not_clamped(make_v2: Any, kwargs: dict[str, Any]) -> None:
    make_v2("s")
    with pytest.raises(InvalidInput):
        ov.set_override("s", "alvaro", **kwargs)
    assert ov.get_overrides("s").agents == {}


def test_set_merges_and_clear_removes(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    ov.set_override("s", "alvaro", stance="Abstención")
    ov.set_override("s", "alvaro", confidence=40)
    item = ov.get_overrides("s").agents["alvaro"]
    assert (item.stance, item.confidence, item.opinion) == ("abstencion", 40, None)
    ov.clear_override("s", "alvaro", field="stance")
    assert ov.get_overrides("s").agents["alvaro"].stance is None
    ov.clear_override("s", "alvaro")
    assert ov.get_overrides("s").agents == {}
    saved = json.loads((data_root / "situations" / "s" / "overrides.json").read_text(encoding="utf-8"))
    assert saved["agents"] == {}


def test_a_fully_fixed_agent_makes_no_llm_call(make_v2: Any) -> None:
    make_v2("s")
    ov.set_override("s", "alvaro", stance="a favor", confidence=90, opinion="Fijada por mí.")
    runtime = FakeRuntime({"one_shot": [reply()]})

    report = briefing_service.build_briefings("s", runtime)

    assert report.from_overrides == ["alvaro"] and report.built == ["pepe"]
    assert len(runtime.calls) == 1 and "Slug: pepe" in runtime.calls[0][1]
    alvaro = briefing_service.review_get("s", "alvaro")
    assert alvaro.opinion == "Fijada por mí." and alvaro.initial_confidence == 90
    assert {s.value for s in alvaro.sources.values()} == {"override"}


def test_a_partly_fixed_agent_gets_the_fixed_field_in_the_prompt_and_in_the_result(make_v2: Any) -> None:
    make_v2("s", agents=("alvaro",))
    ov.set_override("s", "alvaro", stance="a favor")
    runtime = FakeRuntime({"one_shot": [reply(stance="en contra", confidence=33)]})

    briefing_service.build_briefings("s", runtime)

    prompt = runtime.calls[0][1]
    assert "postura inicial: a favor  (FIJADO por el usuario, no lo cambies)" in prompt
    assert '"initial_stance"' not in prompt.split("Devuelve UN objeto JSON")[1]
    stored = briefing_service.review_get("s", "alvaro")
    assert stored.initial_stance == "a favor"  # the model said "en contra"
    assert stored.initial_confidence == 33 and stored.opinion == "Opinión del modelo."
    assert stored.sources["stance"].value == "override" and stored.sources["confidence"].value == "llm"


def test_a_model_reply_missing_a_free_field_is_a_failure_not_a_default(make_v2: Any) -> None:
    make_v2("s", agents=("alvaro",))
    bad = json.dumps({"opinion": "x", "initial_stance": "quizás", "initial_confidence": 10})
    report = briefing_service.build_briefings("s", FakeRuntime({"one_shot": [bad]}))
    assert "alvaro" in report.failed and report.briefing_set.briefings["alvaro"].initial_stance is None
