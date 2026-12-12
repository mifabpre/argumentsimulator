"""services.debates and the `debate` CLI on the new engine: run, rerun, list, replay, confirmation."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime, demo_runtime
from src.main import main
from src.services import briefing as briefing_service
from src.services import debates as debate_service


def brief_reply(stance: str = "a favor") -> str:
    return json.dumps({"opinion": "Opinión.", "initial_stance": stance, "initial_confidence": 60})


def build_ready(make_v2: Any, accept: bool = True) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [brief_reply(), brief_reply("en contra")]}))
    if accept:
        briefing_service.accept("s", "alvaro")
        briefing_service.accept("s", "pepe")


def fake_runtime_patch(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    created: list[Any] = []

    def factory() -> FakeRuntime:
        runtime = demo_runtime()
        created.append(runtime)
        return runtime

    monkeypatch.setattr("src.llm.fake.demo_runtime", factory)
    return created


def cli_run(*extra: str) -> int:
    return main(["debate", "run", "--situation", "s", "--min-turns", "2", "--max-rounds", "1",
                 "--no-input", "--fake", *extra])


def test_start_debate_completes_and_lists_and_replays(make_v2: Any, data_root: Path) -> None:
    build_ready(make_v2)
    prepared = debate_service.prepare_debate("s", {"min_turns_per_agent": 2, "max_rounds": 1})
    assert prepared.unreviewed == []
    runner = debate_service.start_debate(prepared, demo_runtime(), retry_delay_s=0.0)
    assert runner.join(30)

    [summary] = debate_service.list_debates("s")
    assert summary.ref == prepared.record.debate_id and summary.status_es == "completado" and not summary.legacy
    data = debate_service.load_for_replay(summary.ref)
    assert data.kind == "v2" and data.events
    assert debate_service.load_for_replay(summary.ref, "s").events == data.events


def test_unreviewed_briefings_are_reported_by_prepare(make_v2: Any) -> None:
    build_ready(make_v2, accept=False)
    assert debate_service.prepare_debate("s").unreviewed == ["alvaro", "pepe"]


def test_legacy_v1_record_is_listed_and_replays_its_transcript(
    make_v2: Any, data_root: Path, fixtures_dir: Path
) -> None:
    shutil.copy(fixtures_dir / "debate_v1.json", data_root / "debates" / "old_20260101T000000Z.json")
    [summary] = debate_service.list_debates()
    assert summary.legacy and summary.ref == "old_20260101T000000Z.json"
    data = debate_service.load_for_replay(summary.ref)
    assert data.kind == "legacy" and data.text.strip()


def test_cli_debate_confirms_unreviewed_briefings_and_yes_skips_it(
    make_v2: Any, data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    build_ready(make_v2, accept=False)
    created = fake_runtime_patch(monkeypatch)

    monkeypatch.setattr("builtins.input", lambda *a: "n")
    assert cli_run() == 1
    out = capsys.readouterr().out
    assert "no están revisados" in out and "cancelado" in out
    assert not created and not list((data_root / "situations" / "s" / "debates").glob("*.json"))

    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("--yes must not ask"))
    assert cli_run("--yes") == 0
    assert len(list((data_root / "situations" / "s" / "debates").glob("*.json"))) == 1


def test_cli_debate_run_fake_then_replay_list_and_rerun_keep_the_old_file(
    make_v2: Any, data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    build_ready(make_v2)
    fake_runtime_patch(monkeypatch)
    assert cli_run() == 0
    out = capsys.readouterr().out
    assert "RESULTADO" in out

    folder = data_root / "situations" / "s" / "debates"
    [first] = list(folder.glob("*.json"))
    digest = hashlib.sha256(first.read_bytes()).hexdigest()

    assert main(["debate", "replay", first.stem, "--situation", "s"]) == 0
    assert "RESULTADO" in capsys.readouterr().out
    assert main(["debate", "list", "--situation", "s"]) == 0
    assert first.stem in capsys.readouterr().out

    # Re-run (service level): new run, new debate id, the old file stays byte-identical.
    report = debate_service.rerun("s", FakeRuntime({"one_shot": [brief_reply(), brief_reply("en contra")]}))
    assert report.run_id == "r002"
    prepared = debate_service.prepare_debate("s", {"min_turns_per_agent": 2, "max_rounds": 1})
    assert prepared.record.run_id == "r002" and prepared.record.debate_id != first.stem
    runner = debate_service.start_debate(prepared, demo_runtime(), retry_delay_s=0.0)
    assert runner.join(30)
    assert len(list(folder.glob("*.json"))) == 2
    assert hashlib.sha256(first.read_bytes()).hexdigest() == digest
