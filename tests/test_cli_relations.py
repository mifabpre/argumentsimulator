"""`relation` CLI, a demo debate with a relation, and the replay/result views of a record's relations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime, demo_runtime
from src.main import main
from src.services import briefing as briefing_service
from src.services import debates as debate_service
from src.services import relations as rel
from src.ui.tui.replay_screen import replay_screen
from src.ui.tui.result_screen import show_result
from tests.tui_helpers import make_ctx, screen_text


def brief_reply() -> str:
    return json.dumps({"opinion": "Opinión.", "initial_stance": "a favor", "initial_confidence": 60})


@pytest.mark.parametrize("sub", ["show", "set", "clear", "propose"])
def test_every_relation_subcommand_has_help(sub: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["relation", sub, "--help"])
    assert exc.value.code == 0
    assert "--situation" in capsys.readouterr().out


def test_relation_help_lists_the_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["relation", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert all(word in out for word in ("show", "set", "clear", "propose"))


def test_show_set_clear_round_trip(make_v2: Any, capsys: pytest.CaptureFixture[str]) -> None:
    make_v2("s")
    assert main(["relation", "show", "--situation", "s"]) == 0
    assert "No hay relaciones" in capsys.readouterr().out
    argv = ["relation", "set", "--situation", "s", "--from", "alvaro", "--to", "pepe", "--kind", "distrusts"]
    assert main([*argv, "--note", "motivo"]) == 0
    capsys.readouterr()
    assert main(["relation", "show", "--situation", "s"]) == 0
    out = capsys.readouterr().out
    assert "alvaro desconfía de pepe" in out and "motivo" in out and "(tú)" in out
    assert main(["relation", "clear", "--situation", "s", "--from", "alvaro", "--to", "pepe"]) == 0
    assert rel.get_relations("s").relations == []


def test_clear_all_and_clear_without_a_target(make_v2: Any, capsys: pytest.CaptureFixture[str]) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "rival")
    assert main(["relation", "clear", "--situation", "s"]) == 2
    assert main(["relation", "clear", "--situation", "s", "--all"]) == 0
    assert rel.get_relations("s").relations == []


def test_set_with_a_bad_agent_or_self_relation_fails_cleanly(
    make_v2: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    base = ["relation", "set", "--situation", "s", "--kind", "rival"]
    assert main([*base, "--from", "alvaro", "--to", "alvaro"]) == 1
    assert main([*base, "--from", "alvaro", "--to", "marcus-vale"]) == 1
    assert rel.get_relations("s").relations == []


def test_propose_with_fake_prints_and_saves_only_with_accept(
    make_v2: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    assert main(["--fake", "relation", "propose", "--situation", "s"]) == 0
    out = capsys.readouterr().out
    assert "alvaro desconfía de pepe" in out and "--accept" in out
    assert rel.get_relations("s").relations == []
    assert main(["--fake", "relation", "propose", "--situation", "s", "--accept"]) == 0
    stored = rel.get_relations("s")
    assert [(r.pair, r.origin) for r in stored.relations] == [(("alvaro", "pepe"), "llm")]


# --- exit criterion: a demo debate shows the relation only in the holder's prompts ------------------


def demo_debate_with_relation(make_v2: Any) -> tuple[Any, list[tuple[str, str]]]:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "distrusts", "NOTA-SECRETA")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [brief_reply(), brief_reply()]}))
    briefing_service.accept("s", "alvaro")
    briefing_service.accept("s", "pepe")
    prepared = debate_service.prepare_debate("s", {"min_turns_per_agent": 2, "max_rounds": 1})
    runtime = demo_runtime()
    runner = debate_service.start_debate(prepared, runtime, retry_delay_s=0.0)
    assert runner.join(30)
    return prepared, runtime.calls


def test_a_demo_debate_shows_the_relation_only_to_its_holder(make_v2: Any) -> None:
    prepared, calls = demo_debate_with_relation(make_v2)
    holder = [prompt for label, prompt in calls if label == "alvaro"]
    other = [prompt for label, prompt in calls if label == "pepe"]
    assert sum("Tu relación con Pepe: desconfía de." in p for p in holder) == 1
    assert any("NOTA-SECRETA" in p for p in holder)
    assert all("NOTA-SECRETA" not in p and "Tu relación" not in p for p in other)
    assert all(
        "NOTA-SECRETA" not in p and "Tu relación" not in p
        for label, p in calls
        if label not in ("alvaro",)
    )
    record = prepared.record
    assert record.relations.between("alvaro", "pepe") is not None


def test_the_saved_record_replays_with_a_relations_table_and_the_result_screen_shows_it(
    make_v2: Any,
) -> None:
    prepared, _ = demo_debate_with_relation(make_v2)
    debate_id = prepared.record.debate_id
    ctx, _ = make_ctx(["t"])
    replay_screen(ctx, debate_id, "s")
    text = screen_text(ctx)
    assert "Cómo se llevaban en este debate" in text and "desconfía de" in text and "NOTA-SECRETA" in text

    ctx, _ = make_ctx([])
    show_result(ctx, "s", debate_id)
    assert "Cómo se llevaban en este debate" in screen_text(ctx)


def test_a_record_without_relations_shows_no_relations_table(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [brief_reply(), brief_reply()]}))
    briefing_service.accept("s", "alvaro")
    briefing_service.accept("s", "pepe")
    prepared = debate_service.prepare_debate("s", {"min_turns_per_agent": 2, "max_rounds": 1})
    runner = debate_service.start_debate(prepared, demo_runtime(), retry_delay_s=0.0)
    assert runner.join(30)
    ctx, _ = make_ctx([])
    show_result(ctx, "s", prepared.record.debate_id)
    assert "Relaciones" not in screen_text(ctx)
    saved = json.loads(
        (data_root / "situations" / "s" / "debates" / f"{prepared.record.debate_id}.json").read_text(encoding="utf-8")
    )
    assert saved["relations"]["relations"] == []
