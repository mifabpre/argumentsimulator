"""Phase 7: duplicate a persona (draft + review) and duplicate a situation (copy without runs)."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.domain.debate import DebateRecord
from src.domain.persona import Persona, check_persona, persona_hash
from src.errors import Conflict, InvalidInput, NotFound
from src.llm.fake import FakeRuntime
from src.main import main
from src.services import briefing as briefing_service
from src.services import cast as cast_service
from src.services import overrides as override_service
from src.services import relations as relation_service
from src.services import situations as situation_service
from src.services.workspace import workspace_status
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from src.ui.tui.cast_screen import cast_screen
from src.ui.tui.hub import run_tui
from src.ui.tui.tools import tools_menu
from tests.tui_helpers import make_ctx, screen_text


def tree_digest(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def reply(i: int = 0) -> str:
    return json.dumps({"opinion": f"Opinión {i}.", "initial_stance": "a favor", "initial_confidence": 60})


@pytest.fixture
def complete(data_root: Path, make_v2: Callable[..., Any]) -> Path:
    """A situation with brief, private texts, an override, a relation, a run and a debate."""
    make_v2("s")
    override_service.set_override("s", "alvaro", stance="en contra", confidence=80)
    relation_service.set_relation("s", "alvaro", "pepe", "distrusts", note="motivo")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(1), reply(2)]}))
    layout = DataLayout(data_root)
    run_id = situation_service.get("s").current_run_id
    DebateStore(layout).save(
        DebateRecord(debate_id="20261212T101530123456Z-a3f9", situation_slug="s", run_id=run_id or "r001",
                     status="completed", created_at="2026-12-12T10:15:30")
    )
    (data_root / "situations" / "s" / "opinions.json").write_text("{}", encoding="utf-8")
    return data_root / "situations" / "s"


# -- persona --------------------------------------------------------------------------------------


def test_duplicate_draft_keeps_every_field_and_leaves_the_source_untouched(data_root: Path, real_cast: Path) -> None:
    source = real_cast / "pepe.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    data["mood_board"] = {"x": 1}  # unknown extra field
    data["updated_at"] = "2026-01-01T00:00:00"
    source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    before = source.read_bytes()

    draft = cast_service.duplicate_draft("pepe", "Pepe Terco")

    assert draft["slug"] == "pepe-terco" and draft["name"] == "Pepe Terco"
    assert draft["params_reviewed"] is False and draft["cloned_from"] == "pepe"
    assert "updated_at" not in draft and draft["mood_board"] == {"x": 1}
    for key in ("archetype", "values", "red_lines", "persuasibility", "argument_style"):
        assert draft[key] == data[key]
    assert source.read_bytes() == before
    assert not (real_cast / "pepe-terco.json").exists()  # a draft is never saved


def test_explicit_new_slug_and_conflicts_and_bad_names(data_root: Path, real_cast: Path) -> None:
    assert cast_service.duplicate_draft("pepe", "Otro", new_slug="Pepe 2")["slug"] == "pepe-2"
    before = sorted(p.name for p in real_cast.iterdir())
    with pytest.raises(Conflict):
        cast_service.duplicate_draft("pepe", "Alvaro")  # slug "alvaro" exists
    for bad in ("../x", "a/b", "con"):
        with pytest.raises(InvalidInput):
            cast_service.duplicate_draft("pepe", "Nombre", new_slug=bad)
    with pytest.raises(InvalidInput):
        cast_service.duplicate_draft("pepe", "   ")
    with pytest.raises(NotFound):
        cast_service.duplicate_draft("nadie", "X")
    assert sorted(p.name for p in real_cast.iterdir()) == before


def test_cloned_from_does_not_change_the_persona_hash(persona_payload: Callable[..., dict[str, Any]]) -> None:
    base = check_persona(persona_payload()).persona
    cloned = Persona.model_validate({**base.model_dump(), "cloned_from": "otro"})
    assert persona_hash(base) == persona_hash(cloned)
    assert check_persona(persona_payload()).persona.cloned_from == ""  # old files load


def test_the_cli_saves_an_unreviewed_copy(data_root: Path, real_cast: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = (real_cast / "pepe.json").read_bytes()
    assert main(["cast", "duplicate", "--slug", "pepe", "--name", "Pepe Terco"]) == 0
    saved = json.loads((real_cast / "pepe-terco.json").read_text(encoding="utf-8"))
    assert saved["params_reviewed"] is False and saved["cloned_from"] == "pepe"
    assert (real_cast / "pepe.json").read_bytes() == before
    assert "cast review --slug pepe-terco" in capsys.readouterr().out
    assert main(["cast", "duplicate", "--slug", "pepe", "--name", "Pepe Terco"]) != 0  # never overwrites


def test_tui_duplicate_changes_a_value_and_the_review_save_marks_it_reviewed(
    data_root: Path, real_cast: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    before = (real_cast / "pepe.json").read_bytes()
    ctx, _ = make_ctx(["d", "pepe", "Pepe Terco", "s", "persuasibility", "2", "ok", "b"])
    cast_screen(ctx, "s")
    text = screen_text(ctx)
    assert "Haz una copia de Pepe y cambia lo que quieras." in text
    saved = json.loads((real_cast / "pepe-terco.json").read_text(encoding="utf-8"))
    assert saved["persuasibility"] == 2 and saved["params_reviewed"] is True and saved["cloned_from"] == "pepe"
    assert "pepe-terco" in situation_service.get("s").agents
    assert (real_cast / "pepe.json").read_bytes() == before


def test_tui_duplicate_is_saved_at_once_and_ctrl_c_only_skips_the_review(data_root: Path, real_cast: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    names = sorted(p.name for p in real_cast.iterdir())
    # The copy is saved as soon as it exists (not reviewed); Ctrl+C in the review only skips the review.
    ctx, _ = make_ctx(["d", "pepe", "Pepe Terco", "n", "persuasibility", "2", KeyboardInterrupt, "b"])
    cast_screen(ctx, "s")
    assert sorted(p.name for p in real_cast.iterdir()) == sorted([*names, "pepe-terco.json"])
    kept = json.loads((real_cast / "pepe-terco.json").read_text(encoding="utf-8"))
    assert kept["params_reviewed"] is False and kept["persuasibility"] != 2
    assert "Guardado: Pepe Terco." in screen_text(ctx)
    (real_cast / "pepe-terco.json").unlink()
    ctx, _ = make_ctx(["d", "pepe", KeyboardInterrupt, "b"])  # at the name question
    cast_screen(ctx, "s")
    assert sorted(p.name for p in real_cast.iterdir()) == names


# -- situation ------------------------------------------------------------------------------------


def test_duplicate_copies_authored_files_and_nothing_else(data_root: Path, complete: Path) -> None:
    before = tree_digest(complete)
    copy = situation_service.duplicate("s", "Copia de S")
    target = data_root / "situations" / "copia-de-s"

    assert tree_digest(complete) == before  # the source is byte-identical
    assert copy.slug == "copia-de-s" and copy.title == "Copia de S"
    assert copy.current_run_id is None and copy.duplicated_from == "s" and copy.migrated_from is None
    source = situation_service.get("s")
    assert copy.agents == source.agents and copy.debate_defaults == source.debate_defaults
    files = tree_digest(target)
    for name in ("brief.md", "overrides.json", "relations.json", "private/alvaro.md", "private/pepe.md"):
        assert files[name] == before[name]
    assert set(files) == {
        "situation.json", "brief.md", "overrides.json", "relations.json", "private/alvaro.md", "private/pepe.md",
    }
    stored = json.loads((target / "situation.json").read_text(encoding="utf-8"))
    assert stored["slug"] == "copia-de-s" and stored["current_run_id"] is None
    assert not (data_root / "tmp").exists()


def test_duplicate_with_an_edited_brief_and_unknown_fields(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    path = data_root / "situations" / "s" / "situation.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["custom"] = {"keep": True}
    path.write_text(json.dumps(data), encoding="utf-8")
    situation_service.duplicate("s", "Otra", brief="Brief nuevo.")
    target = data_root / "situations" / "otra"
    assert (target / "brief.md").read_text(encoding="utf-8") == "Brief nuevo.\n"
    assert json.loads((target / "situation.json").read_text(encoding="utf-8"))["custom"] == {"keep": True}
    assert "Brief compartido." in (data_root / "situations" / "s" / "brief.md").read_text(encoding="utf-8")
    with pytest.raises(InvalidInput):
        situation_service.duplicate("s", "Vacia", brief="  ")
    assert not (data_root / "situations" / "vacia").exists()


def test_inactive_override_entries_are_copied_as_they_are(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    (data_root / "situations" / "s" / "overrides.json").write_text(
        '{"agents": {"zoe": {"stance": "neutral"}}, "extra": 1}', encoding="utf-8"
    )
    situation_service.duplicate("s", "Copia")
    assert (data_root / "situations" / "copia" / "overrides.json").read_bytes() == (
        data_root / "situations" / "s" / "overrides.json"
    ).read_bytes()


def test_existing_target_is_a_conflict_and_writes_nothing(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    make_v2("t", brief="Otro brief.")
    before = tree_digest(data_root / "situations")
    with pytest.raises(Conflict):
        situation_service.duplicate("s", "t")
    with pytest.raises(Conflict):
        situation_service.duplicate("s", "S")  # same slug as the source
    assert tree_digest(data_root / "situations") == before
    for bad in ("../x", "a/b", "con"):
        with pytest.raises(InvalidInput):
            situation_service.duplicate("s", bad)


def test_a_failed_move_leaves_no_folder_and_no_temp(
    data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    before = tree_digest(data_root)
    real_replace = os.replace

    def failing(src: Any, dst: Any) -> None:
        if Path(dst).name == "copia":
            raise OSError("disk full")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", failing)
    with pytest.raises(OSError):
        situation_service.duplicate("s", "Copia")
    monkeypatch.undo()
    assert not (data_root / "situations" / "copia").exists()
    assert not list((data_root / "tmp").glob("dup-*")) if (data_root / "tmp").exists() else True
    assert tree_digest(data_root) == before


def test_a_legacy_source_is_refused_with_the_migrate_hint(data_root: Path, make_situation: Callable[..., Path]) -> None:
    folder = make_situation("viejo")
    (folder / "opinions.json").write_text("{}", encoding="utf-8")
    before = tree_digest(folder)
    with pytest.raises(NotFound) as exc:
        situation_service.duplicate("viejo", "Nuevo")
    assert "migrate" in exc.value.message_es
    assert not (data_root / "situations" / "nuevo").exists()
    assert tree_digest(folder) == before


def test_the_copy_of_a_complete_situation_starts_at_briefing(data_root: Path, complete: Path) -> None:
    situation_service.duplicate("s", "Copia")
    status = workspace_status("copia")
    assert [step.state for step in status.steps[:3]] == ["hecho", "hecho", "pendiente"]
    assert "Todavía no hay briefings" in status.steps[2].reason_es


def test_a_copy_is_independent_of_its_source(data_root: Path, complete: Path) -> None:
    situation_service.duplicate("s", "Copia")
    situation_service.set_brief("copia", "Cambiado.")
    assert situation_service.show("s").brief == "Brief compartido."
    assert relation_service.get_relations("copia").relations  # relations came along


def test_cli_situation_duplicate(data_root: Path, make_v2: Callable[..., Any], capsys: pytest.CaptureFixture[str]) -> None:
    make_v2("s")
    (data_root / "nuevo-brief.md").write_text("Desde archivo.", encoding="utf-8")
    assert main(["situation", "duplicate", "--from", "s", "--title", "Copia", "--brief-file", "nuevo-brief.md"]) == 0
    assert situation_service.show("copia").brief == "Desde archivo."
    capsys.readouterr()
    assert main(["situation", "duplicate", "--from", "s", "--title", "Copia"]) != 0  # conflict
    outside = data_root.parent / "fuera.md"
    outside.write_text("x", encoding="utf-8")
    assert main(["situation", "duplicate", "--from", "s", "--title", "Otra", "--brief-file", str(outside)]) != 0
    assert not (data_root / "situations" / "otra").exists()


@pytest.mark.parametrize("argv", [["cast", "duplicate"], ["situation", "duplicate"]])
def test_help_exits_zero(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main([*argv, "--help"])
    assert exc.value.code == 0
    assert "--" in capsys.readouterr().out


def test_hub_duplicates_a_situation_and_opens_its_workspace(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["d", "s", "Copia s", "n", "b", "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "La copia 'Copia s' está lista, sin debates ni preparación." in text
    assert situation_service.get("copia-s").duplicated_from == "s"


def test_hub_edits_the_brief_and_ctrl_c_before_the_copy_writes_nothing(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["d", "s", "Copia s", "s", "Brief editado.", ".fin", "b", "q"])
    run_tui(ctx)
    assert situation_service.show("copia-s").brief == "Brief editado."
    names = sorted(p.name for p in (data_root / "situations").iterdir())
    ctx, _ = make_ctx(["d", "s", "Otra", "s", KeyboardInterrupt, "q"])
    run_tui(ctx)
    assert sorted(p.name for p in (data_root / "situations").iterdir()) == names


def test_tools_menu_offers_both_duplicates(data_root: Path, real_cast: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["duplicarp", "pepe", "Pepe Dos", "ok", "duplicars", "s", "Copia t", "n", "b"])
    tools_menu(ctx)
    assert (real_cast / "pepe-dos.json").is_file()
    assert (data_root / "situations" / "copia-t" / "situation.json").is_file()


def test_a_private_file_that_resolves_outside_is_refused_and_nothing_is_left(
    data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    secret = data_root.parent / "secreto.md"
    secret.write_text("fuera", encoding="utf-8")
    link = data_root / "situations" / "s" / "private" / "extra.md"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available for this account")
    with pytest.raises(InvalidInput):
        situation_service.duplicate("s", "Copia")
    assert not (data_root / "situations" / "copia").exists()
    assert not (data_root / "tmp").exists()


def test_the_private_refusal_path_without_symlink_privilege(
    data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    import src.storage.situations as store_module

    real = store_module.safe_join

    def escaping(root: Any, *parts: str) -> Path:
        if parts and parts[-1] == "pepe.md" and Path(root).name == "private" and "s" in Path(root).parts:
            raise InvalidInput("La ruta solicitada queda fuera de la carpeta de datos.")
        return real(root, *parts)

    monkeypatch.setattr(store_module, "safe_join", escaping)
    with pytest.raises(InvalidInput):
        situation_service.duplicate("s", "Copia")
    assert not (data_root / "situations" / "copia").exists()
    assert not (data_root / "tmp").exists()


def test_a_non_utf8_brief_file_is_an_input_error(
    data_root: Path, make_v2: Callable[..., Any], capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    (data_root / "malo.md").write_bytes(bytes([0xFF, 0xFE, 0xD8, 0x41]))
    assert main(["situation", "duplicate", "--from", "s", "--title", "Copia", "--brief-file", "malo.md"]) != 0
    captured = capsys.readouterr()
    assert "UTF-8" in captured.out + captured.err
    assert not (data_root / "situations" / "copia").exists()


def test_the_review_messages_use_the_current_draft_slug(
    data_root: Path, real_cast: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    draft = cast_service.duplicate_draft("pepe", "Pepe Terco")
    (real_cast / "pepe-terco.json").write_text(json.dumps(draft), encoding="utf-8")  # appears meanwhile
    ctx, _ = make_ctx(["ok", "q"])
    from src.ui.tui.cast_screen import review_persona

    assert review_persona(ctx, draft, existing=False, allow_overwrite=False) is False
    assert "Ya existe un personaje llamado Pepe Terco. No se reemplaza." in screen_text(ctx)
