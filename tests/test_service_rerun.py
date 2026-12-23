"""prepare_rerun: a new run from the current personas; nothing old is touched."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from src.llm.fake import FakeRuntime
from src.services import briefing as briefing_service
from src.services import overrides as override_service
from src.services.debates import prepare_rerun


def reply(stance: str = "a favor") -> str:
    return json.dumps({"opinion": "Opinión.", "initial_stance": stance, "initial_confidence": 55})


def tree(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*")) if p.is_file()
    }


def test_rerun_creates_r002_with_current_personas_and_keeps_everything_else(
    make_v2: Any, real_cast: Path, data_root: Path
) -> None:
    make_v2("s")
    override_service.set_override("s", "alvaro", stance="en contra")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    briefing_service.accept("s", "alvaro")
    folder = data_root / "situations" / "s"
    kept = {name: digest for name, digest in tree(folder).items() if name.startswith("runs/r001/")}
    fixed = {name: tree(folder)[name] for name in ("brief.md", "overrides.json", "private/alvaro.md", "private/pepe.md")}

    persona = json.loads((real_cast / "alvaro.json").read_text(encoding="utf-8"))
    persona["verbosity"] = 9
    (real_cast / "alvaro.json").write_text(json.dumps(persona), encoding="utf-8")

    runtime = FakeRuntime({"one_shot": [reply(), reply()]})
    report = prepare_rerun("s", runtime)

    after = tree(folder)
    assert report.run_id == "r002" and sorted(report.briefing_set.briefings) == ["alvaro", "pepe"]
    assert {n: after[n] for n in kept} == kept  # r001 untouched, including the old reviewed flag
    assert {n: after[n] for n in fixed} == fixed
    new_snapshot = json.loads((folder / "runs" / "r002" / "personas" / "alvaro.json").read_text(encoding="utf-8"))
    assert new_snapshot["verbosity"] == 9
    assert len(runtime.calls) == 2 and "Verbosidad: 9/10" in runtime.calls[0][1]
    assert all(not b.reviewed for b in report.briefing_set.briefings.values())
    assert json.loads((folder / "situation.json").read_text(encoding="utf-8"))["current_run_id"] == "r002"


def test_the_overrides_apply_again_in_the_new_run(make_v2: Any) -> None:
    make_v2("s")
    override_service.set_override("s", "alvaro", stance="en contra", confidence=70, opinion="Fija.")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply()]}))
    runtime = FakeRuntime({"one_shot": [reply("a favor")]})
    report = prepare_rerun("s", runtime)
    assert report.from_overrides == ["alvaro"] and len(runtime.calls) == 1
    assert report.briefing_set.briefings["alvaro"].initial_stance == "en contra"


def test_old_debates_survive_a_rerun(make_v2: Any, data_root: Path) -> None:
    from src.domain.debate import DebateRecord
    from src.storage.debates import DebateStore
    from src.storage.paths import DataLayout

    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    store = DebateStore(DataLayout(data_root))
    path = store.save(DebateRecord(debate_id="d1", situation_slug="s", run_id="r001", status="completed"))
    before = path.read_bytes()
    prepare_rerun("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    assert path.read_bytes() == before


def test_an_all_fail_rerun_keeps_the_previous_good_run_current(make_v2: Any, data_root: Path) -> None:
    from src.errors import LLMError
    from src.services.workspace import workspace_status

    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    briefing_service.accept("s", "alvaro")
    briefing_service.accept("s", "pepe")
    folder = data_root / "situations" / "s"

    report = prepare_rerun("s", FakeRuntime({"one_shot": [LLMError("caído"), "basura"]}))

    assert report.run_id == "r002" and not report.switched and report.previous_run_id == "r001"
    assert json.loads((folder / "situation.json").read_text(encoding="utf-8"))["current_run_id"] == "r001"
    assert workspace_status("s").step("briefing").state == "hecho"  # the user is not stranded
    assert all(b.reviewed for b in briefing_service.load_current_briefings("s").briefings.values())


def test_a_partial_rerun_stays_a_draft_and_the_previous_complete_run_stays_current(
    make_v2: Any, data_root: Path
) -> None:
    from src.errors import LLMError

    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    report = prepare_rerun("s", FakeRuntime({"one_shot": [reply(), LLMError("caído")]}))
    assert report.run_id == "r002" and report.draft and not report.switched
    assert list(report.failed) == ["pepe"]
    assert json.loads((data_root / "situations" / "s" / "situation.json").read_text(encoding="utf-8"))[
        "current_run_id"
    ] == "r001"
    assert all(b.ok for b in briefing_service.load_current_briefings("s").briefings.values())


def test_a_complete_rerun_switches_to_the_new_run(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    report = prepare_rerun("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    assert report.switched and not report.draft
    assert json.loads((data_root / "situations" / "s" / "situation.json").read_text(encoding="utf-8"))[
        "current_run_id"
    ] == "r002"


def test_a_first_build_that_fails_entirely_does_not_point_at_an_empty_run(
    make_v2: Any, data_root: Path
) -> None:
    from src.errors import LLMError

    make_v2("s")
    report = briefing_service.build_briefings("s", FakeRuntime({"one_shot": [LLMError("a"), LLMError("b")]}))
    assert not report.switched
    saved = json.loads((data_root / "situations" / "s" / "situation.json").read_text(encoding="utf-8"))
    assert saved["current_run_id"] is None
