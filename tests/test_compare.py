"""Phase 8: compare two debates of one situation. Pure engine, read-only service, screens and CLI."""

from __future__ import annotations

import hashlib
import io
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.domain.briefing import Briefing
from src.domain.debate import DebateConfig, DebateRecord, Outcome, RedLineFlag, Turn, Vote
from src.domain.overrides import AgentOverride
from src.domain.relations import Relation, RelationKind, RelationSet
from src.domain.situation import Situation
from src.engine.compare import compare_records
from src.errors import InvalidInput
from src.main import main
from src.services import debates as debate_service
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from src.storage.situations import SituationStore
from src.ui.console import agent_styles, make_console
from src.ui.render import comparison_tables
from src.ui.tui.compare_screen import compare_screen
from src.ui.tui.result_screen import result_screen
from src.ui.tui.tools import tools_menu
from tests.engine_helpers import ScriptedDebate, make_engine, make_record, run_to_end
from tests.tui_helpers import make_ctx, screen_text

ID_A = "20261212T101530123456Z-aaaa"
ID_B = "20261212T111530123456Z-bbbb"
TWO = {"ana": ("a favor", 80, 5, 5, 10), "beto": ("en contra", 70, 5, 5, 10)}


def rec(debate_id: str, situation: str = "s", agents: Any = None, config: DebateConfig | None = None, **kw: Any) -> DebateRecord:
    record = make_record(agents or TWO, config or DebateConfig(max_rounds=2, seed=1), situation)
    record.debate_id = debate_id
    record.status = "completed"
    for key, value in kw.items():
        setattr(record, key, value)
    return record


def turn(agent: str, round_: int, stance: str, confidence: int, n: int = 1, **kw: Any) -> Turn:
    return Turn(turn_id=f"{agent}-{round_}-{n}", discussion_id=f"R{round_}-P1", round=round_, agent=agent,
                stance=stance, confidence=confidence, **kw)


def save_situation(layout: DataLayout, slug: str = "s") -> None:
    SituationStore(layout).save(Situation(slug=slug, title=slug, agents=list(TWO)))


def tree_digest(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and "logs" not in p.relative_to(folder).parts  # the CLI's own log file is not data
    }


# ----------------------------------------------------------------------------- engine


def test_config_and_one_persona_param_differ_and_the_seed_is_informative() -> None:
    left = rec(ID_A)
    right = rec(ID_B, config=DebateConfig(max_rounds=3, seed=2))
    right.personas["ana"].persuasibility = 8
    result = compare_records(left, right)
    assert [(d.path, d.left, d.right) for d in result.config_diffs] == [("max_rounds", "2", "3")]
    assert result.seed == (1, 2)
    assert [a.agent for a in result.agents if a.param_diffs] == ["ana"]
    ana = result.agents[0]
    assert [(d.path, d.left, d.right) for d in ana.param_diffs] == [("persuasibilidad", "5", "8")]
    assert any(d.path == "asertividad" for d in ana.param_same)
    assert [d.path for d in result.config_same if d.path == "seed"] == []


def test_identical_config_gives_no_config_row_and_run_model_demo_are_compared() -> None:
    result = compare_records(rec(ID_A), rec(ID_B))
    assert result.config_diffs == []
    other = rec(ID_B, run_id="r002", model="otro/modelo", demo=True)
    paths = {d.path: (d.left, d.right) for d in compare_records(rec(ID_A), other).config_diffs}
    assert paths == {"run_id": ("r001", "r002"), "model": ("fake/model", "otro/modelo"), "demo": ("no", "sí")}


def test_outcome_counts_weighted_and_votes_with_a_failed_vote() -> None:
    left = rec(ID_A, outcome=Outcome(label="a favor", counts={"a favor": 2}, weighted={"a favor": 150}),
               votes=[Vote(agent="ana", choice="a favor", confidence=80), Vote(agent="beto", choice="a favor", confidence=70)])
    right = rec(ID_B, outcome=Outcome(label="empate", counts={"a favor": 1, "en contra": 1}),
                votes=[Vote(agent="ana", choice="a favor", confidence=80), Vote(agent="beto", status="failed")])
    result = compare_records(left, right)
    assert (result.outcome_left.label, result.outcome_right.label) == ("a favor", "empate")
    assert result.outcome_right.counts == {"a favor": 1, "en contra": 1}
    assert result.outcome_left.weighted == {"a favor": 150}
    assert [(v.agent, v.left, v.right) for v in result.votes] == [
        ("ana", "a favor 80", "a favor 80"),
        ("beto", "a favor 70", "sin respuesta"),
    ]


def test_a_stance_change_in_round_two_gives_trajectory_changes_and_capped_turns() -> None:
    left = rec(ID_A, turns=[turn("ana", 1, "a favor", 80), turn("ana", 2, "a favor", 75)],
               votes=[Vote(agent="ana", choice="a favor", confidence=75)])
    right = rec(
        ID_B,
        turns=[
            turn("ana", 1, "a favor", 80),
            turn("ana", 1, "a favor", 78, n=2),
            turn("ana", 2, "en contra", 55, capped=True, raw_stance="en contra", raw_confidence=90),
            turn("ana", 3, "en contra", 50, n=3, kind="plenary"),
        ],
        votes=[Vote(agent="ana", choice="en contra", confidence=50)],
    )
    ana = compare_records(left, right).agents[0]
    assert [s.labelled for s in ana.trajectory_left] == ["inicial a favor 80", "R1 a favor 80", "R2 a favor 75", "voto a favor 75"]
    assert [s.labelled for s in ana.trajectory_right] == [
        "inicial a favor 80", "R1 a favor 78", "R2 en contra 55", "pleno en contra 50", "voto en contra 50",
    ]
    assert ana.stance_changes == (0, 1)
    assert ana.capped_turns == (0, 1)


def test_red_line_flags_show_per_agent_and_debate() -> None:
    flag = RedLineFlag(index=1, text="linea roja uno", explanation="x")
    right = rec(ID_B, turns=[turn("beto", 1, "en contra", 70, red_line_flags=[flag])])
    beto = compare_records(rec(ID_A), right).agents[1]
    assert beto.red_flags_left == []
    assert beto.red_flags_right == ["R1-P1: línea roja 1 · linea roja uno"]


def test_agents_in_only_one_debate_are_listed_and_not_compared() -> None:
    right = rec(ID_B, agents={"ana": TWO["ana"], "carla": ("a favor", 60, 5, 5, 10)})
    result = compare_records(rec(ID_A), right)
    assert result.agents_only_left == ["beto"]
    assert result.agents_only_right == ["carla"]
    assert [a.agent for a in result.agents] == ["ana"]
    assert result.names["carla"] == "Carla"
    votes = {v.agent: (v.left, v.right) for v in result.votes}
    assert votes["beto"][1] == "no participa"
    assert votes["carla"][0] == "no participa"


def test_briefing_override_and_relation_differences() -> None:
    left = rec(ID_A)
    right = rec(ID_B)
    right.briefings["ana"] = Briefing(agent="ana", initial_stance="en contra", initial_confidence=40)
    right.overrides.agents["beto"] = AgentOverride(stance="a favor")
    right.relations = RelationSet(relations=[Relation(source="ana", target="beto", kind=RelationKind.DISTRUSTS, note="motivo")])
    result = compare_records(left, right)
    assert {(d.agent, d.path) for d in result.briefing_diffs} == {("ana", "postura inicial"), ("ana", "confianza inicial")}
    assert [(d.agent, d.path, d.left, d.right) for d in result.override_diffs] == [
        ("beto", "override de postura", "sin fijar", "a favor")
    ]
    assert [(d.agent, d.path, d.left, d.right) for d in result.relation_diffs] == [
        ("ana", "relación hacia Beto", "sin relación", "desconfía de: motivo")
    ]
    assert compare_records(left, rec(ID_B)).relation_diffs == []


def test_an_interrupted_debate_without_outcome_shows_sin_resultado() -> None:
    right = rec(ID_B, status="interrupted")
    result = compare_records(rec(ID_A, outcome=Outcome(label="a favor")), right)
    assert result.outcome_right.label == "sin resultado"
    assert result.votes[0].right == "sin voto"
    out = io.StringIO()
    console = make_console(file=out, plain=True, width=100)
    for item in comparison_tables(result, agent_styles(result.names)):
        console.print(item)
    assert "sin resultado" in out.getvalue()
    assert "interrumpido" in out.getvalue()


def test_the_records_are_not_modified() -> None:
    left, right = rec(ID_A), rec(ID_B, config=DebateConfig(max_rounds=3))
    before = (left.model_dump(), right.model_dump())
    compare_records(left, right)
    assert (left.model_dump(), right.model_dump()) == before


# ----------------------------------------------------------------------------- render


def test_golden_render_width_100_without_color(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    left = rec(ID_A, outcome=Outcome(label="a favor", counts={"a favor": 2}),
               turns=[turn("ana", 1, "a favor", 80)], votes=[Vote(agent="ana", choice="a favor", confidence=80)])
    right = rec(ID_B, config=DebateConfig(max_rounds=3, seed=2), status="interrupted",
                turns=[turn("ana", 1, "en contra", 60, capped=True)])
    right.personas["ana"].persuasibility = 8
    result = compare_records(left, right)
    out = io.StringIO()
    console = make_console(file=out, plain=True, width=100)
    for item in comparison_tables(result, agent_styles(result.names)):
        console.print(item)
    golden = Path(__file__).parent / "golden" / "compare_plain.txt"
    assert out.getvalue() == golden.read_text(encoding="utf-8", newline="")


def test_show_all_adds_the_rows_that_do_not_change() -> None:
    result = compare_records(rec(ID_A), rec(ID_B, config=DebateConfig(max_rounds=3)))

    def text(show_all: bool) -> str:
        out = io.StringIO()
        console = make_console(file=out, plain=True, width=100)
        for item in comparison_tables(result, agent_styles(result.names), show_all=show_all):
            console.print(item)
        return out.getvalue()

    short, full = text(False), text(True)
    assert "max_rounds" in short and "plenary" not in short
    assert "plenary" in full and "≠ max_rounds" in full


# ----------------------------------------------------------------------------- service


@pytest.fixture
def stored(data_root: Path) -> DataLayout:
    """Two saved v2 debates of 's', one of 't', and a legacy file."""
    layout = DataLayout(data_root)
    for slug in ("s", "t"):
        save_situation(layout, slug)
    store = DebateStore(layout)
    store.save(rec(ID_A, outcome=Outcome(label="a favor", counts={"a favor": 2})))
    store.save(rec(ID_B, config=DebateConfig(max_rounds=3)))
    store.save(rec("20261212T121530123456Z-cccc", situation="t"))
    (data_root / "debates").mkdir(exist_ok=True)
    (data_root / "debates" / "s_20250101T000000Z.json").write_text("{}", encoding="utf-8")
    return layout


def test_the_service_compares_two_debates_of_one_situation(stored: DataLayout) -> None:
    result = debate_service.compare_debates("s", ID_A, ID_B, layout=stored)
    assert (result.left_id, result.right_id) == (ID_A, ID_B)
    assert [d.path for d in result.config_diffs] == ["max_rounds"]
    assert debate_service.compare_debates(None, ID_A, ID_B, layout=stored).left_id == ID_A  # situation inferred


@pytest.mark.parametrize(
    ("situation", "a", "b", "fragment"),
    [
        ("s", ID_A, "s_20250101T000000Z.json", "formato nuevo"),
        ("s", "s_20250101T000000Z.json", ID_A, "formato nuevo"),
        ("s", ID_A, "20261212T121530123456Z-cccc", "situación 't'"),
        (None, ID_A, "20261212T121530123456Z-cccc", "situación 't'"),
        ("s", ID_A, ID_A, "distintos"),
        ("s", ID_A, "20261212T000000000000Z-ffff", "No existe"),
    ],
)
def test_refused_comparisons_give_invalid_input_in_spanish(
    stored: DataLayout, situation: str | None, a: str, b: str, fragment: str
) -> None:
    with pytest.raises(InvalidInput) as exc:
        debate_service.compare_debates(situation, a, b, layout=stored)
    assert fragment in exc.value.message_es


def test_compare_is_read_only_starts_no_runtime_and_needs_no_cast_or_private(
    stored: DataLayout, data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("a runtime was constructed")

    monkeypatch.setattr("src.llm.fake.FakeRuntime.__init__", boom)
    shutil.rmtree(data_root / "cast", ignore_errors=True)
    shutil.rmtree(data_root / "situations" / "s" / "private", ignore_errors=True)
    before = tree_digest(data_root)
    debate_service.compare_debates("s", ID_A, ID_B)
    assert main(["debate", "compare", ID_A, ID_B, "--all"]) == 0
    assert "max_rounds" in capsys.readouterr().out
    ctx, _ = make_ctx(["b"])
    compare_screen(ctx, "s", ID_A, ID_B)
    assert tree_digest(data_root) == before


# ----------------------------------------------------------------------------- screens and CLI


@pytest.fixture
def played(data_root: Path) -> DataLayout:
    """Two debates of 's' played by the fake runtime and saved with their event logs."""
    layout = DataLayout(data_root)
    save_situation(layout)
    store = DebateStore(layout)
    for debate_id, config in ((ID_A, DebateConfig(max_rounds=1, min_turns_per_agent=2)), (ID_B, DebateConfig(max_rounds=2, min_turns_per_agent=2))):
        record = rec(debate_id, config=config)
        record.status = "running"
        engine, _, _ = make_engine(ScriptedDebate(TWO), record, store=store)
        run_to_end(engine)
    return layout


def test_compare_from_the_resultado_step_with_scripted_input(played: DataLayout, data_root: Path) -> None:
    before = tree_digest(data_root)
    # pick the newest debate (B), compare, pick the only other (A), toggle all rows, toggle back, back, back
    ctx, reader = make_ctx(["1", "c", "1", "t", "t", "b", "b"])
    result_screen(ctx, "s")
    text = screen_text(ctx)
    assert "Comparar con otro debate" in text
    assert "Primer debate:" in text and "Segundo debate:" in text
    assert ID_A not in text and ID_B not in text  # a debate is named by its date, never by its id
    assert "Vueltas como máximo" in text and "Reunión general" in text  # the second one only after 't'
    assert "max_rounds" not in text and "plenary" not in text and "Semilla" not in text
    other = [p for p in reader.prompts if p.startswith(">")]
    assert len(other) == 7
    assert tree_digest(data_root) == before


def test_compare_from_herramientas(played: DataLayout) -> None:
    index = 1 + ["personajes", "editar", "duplicarp", "situaciones", "duplicars", "debates", "repetir", "comparar"].index("comparar")
    ctx, _ = make_ctx([str(index), "1", "1", "1", "b", "b"])
    tools_menu(ctx)
    text = screen_text(ctx)
    assert "Comparar dos debates" in text
    assert "Primer debate:" in text and "Cómo se configuró" in text


def test_the_second_list_excludes_the_first_debate_and_legacy(stored: DataLayout) -> None:
    ctx, reader = make_ctx(["s", ID_A, "b", "b"])
    from src.ui.tui.compare_screen import compare_flow

    compare_flow(ctx)
    text = screen_text(ctx)
    second_menu = text.split("Elige el segundo debate", 1)[1]
    assert "1) " in second_menu and "2) " not in second_menu.split("b) Volver")[0]  # only the other debate
    assert ID_A not in text and ID_B not in text
    assert "s_20250101" not in text


def test_a_situation_with_one_debate_cannot_be_compared(data_root: Path) -> None:
    layout = DataLayout(data_root)
    save_situation(layout)
    DebateStore(layout).save(rec(ID_A))
    from src.ui.tui.compare_screen import compare_flow

    ctx, _ = make_ctx(["s"])
    compare_flow(ctx)
    assert "Para comparar necesitas al menos dos debates de este tema." in screen_text(ctx)


def test_cli_compare_prints_plain_text_and_all_adds_rows(played: DataLayout, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["debate", "compare", ID_A, ID_B, "--situation", "s"]) == 0
    short = capsys.readouterr().out
    assert "max_rounds" in short and "plenary" not in short and "\x1b[" not in short
    assert main(["debate", "compare", ID_A, ID_B, "--all"]) == 0
    assert "plenary" in capsys.readouterr().out


def test_cli_compare_errors_and_help(played: DataLayout, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["debate", "compare", ID_A, ID_A]) == 1
    assert "distintos" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main(["debate", "compare", "--help"])
    assert exc.value.code == 0
    assert "--all" in capsys.readouterr().out
