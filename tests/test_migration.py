"""Legacy migration: additive, idempotent, never touches the old files."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from src.domain.briefing import FieldSource
from src.main import main
from src.services import briefing as briefing_service
from src.storage.migration import migrate_legacy
from src.storage.paths import DataLayout


def digest_tree(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def legacy(data_root: Path, make_situation, fixtures_dir: Path) -> Path:
    folder = make_situation("raceengineersarguments")
    shutil.copy(fixtures_dir / "situation" / "opinions_v1.json", folder / "opinions.json")
    (data_root / "debates" / "viejo_20260101T000000Z.json").write_text("{}", encoding="utf-8")
    return folder


def test_migration_adds_files_and_leaves_every_original_byte_identical(
    legacy: Path, data_root: Path
) -> None:
    before = digest_tree(legacy)
    debates_before = digest_tree(data_root / "debates")

    report = migrate_legacy(DataLayout(data_root))

    after = digest_tree(legacy)
    assert [m.slug for m in report.migrated] == ["raceengineersarguments"]
    for name, value in before.items():
        assert after[name] == value, f"{name} changed"
    added = set(after) - set(before)
    assert "situation.json" in added and "runs/r000-legacy/run.json" in added
    assert "runs/r000-legacy/briefings.json" in added
    assert digest_tree(data_root / "debates") == debates_before


def test_a_second_run_is_a_no_op(legacy: Path, data_root: Path) -> None:
    migrate_legacy(DataLayout(data_root))
    snapshot = digest_tree(legacy)
    second = migrate_legacy(DataLayout(data_root))
    assert second.migrated == [] and digest_tree(legacy) == snapshot


def test_dry_run_writes_nothing(legacy: Path, data_root: Path) -> None:
    before = digest_tree(legacy)
    report = migrate_legacy(DataLayout(data_root), dry_run=True)
    assert report.dry_run and report.pending and digest_tree(legacy) == before


def test_the_legacy_snapshot_uses_the_embedded_personas_not_the_cast(
    legacy: Path, data_root: Path, real_cast: Path
) -> None:
    migrate_legacy(DataLayout(data_root))
    snapshot = json.loads((legacy / "runs" / "r000-legacy" / "personas" / "alvaro.json").read_text(encoding="utf-8"))
    current = json.loads((real_cast / "alvaro.json").read_text(encoding="utf-8"))
    assert snapshot["params_reviewed"] is False and snapshot["migrated_from"] == "opinions.json"
    assert snapshot["assertiveness"] == 5 and current["assertiveness"] == 7


def test_migrated_briefings_are_ok_llm_sourced_and_unreviewed(legacy: Path, data_root: Path) -> None:
    migrate_legacy(DataLayout(data_root))
    situation = json.loads((legacy / "situation.json").read_text(encoding="utf-8"))
    assert situation["agents"] == ["alvaro", "pepe"] and situation["current_run_id"] == "r000-legacy"
    briefings = briefing_service.load_current_briefings("raceengineersarguments").briefings
    assert all(b.ok and not b.reviewed for b in briefings.values())
    assert briefings["alvaro"].initial_stance == "a favor" and briefings["alvaro"].initial_confidence == 84
    assert set(briefings["alvaro"].sources.values()) == {FieldSource.LLM}


def test_a_legacy_failed_briefing_becomes_a_failed_one_without_a_stance(
    data_root: Path, make_situation
) -> None:
    folder = make_situation("s")
    entries = [{
        "persona": {"slug": "alvaro", "name": "A", "archetype": "x"},
        "opinion": "[briefing failed: sin servidor]", "initial_stance": "abstencion", "initial_confidence": 50,
    }]
    (folder / "opinions.json").write_text(json.dumps(entries), encoding="utf-8")
    migrate_legacy(DataLayout(data_root))
    failed = briefing_service.load_current_briefings("s").briefings["alvaro"]
    assert failed.status == "failed" and failed.initial_stance is None and "sin servidor" in failed.error


def test_a_situation_without_opinions_gets_no_run(data_root: Path, make_situation) -> None:
    folder = make_situation("s")
    migrate_legacy(DataLayout(data_root))
    situation = json.loads((folder / "situation.json").read_text(encoding="utf-8"))
    assert situation["current_run_id"] is None and situation["agents"] == ["alvaro", "pepe"]
    assert not (folder / "runs").exists()


def test_invalid_folder_names_are_skipped_with_a_warning(data_root: Path) -> None:
    (data_root / "situations" / "Mala Carpeta").mkdir()
    report = migrate_legacy(DataLayout(data_root))
    assert report.migrated == [] and any("Mala Carpeta" in w for w in report.warnings)
    assert not (data_root / "situations" / "Mala Carpeta" / "situation.json").exists()


def test_the_app_migrates_at_start_and_says_so(
    legacy: Path, data_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["situation", "list"]) == 0
    captured = capsys.readouterr()
    assert "raceengineersarguments" in captured.out
    assert "[migración]" in captured.err and "no se tocan" in captured.err
    assert "se añaden" in captured.err and "se añadirían" not in captured.err  # real write wording
    assert (legacy / "situation.json").is_file()
    assert main(["situation", "list"]) == 0
    assert "[migración]" not in capsys.readouterr().err


def test_the_explicit_command_supports_dry_run(
    legacy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["migrate", "--dry-run"]) == 0
    assert "se añadirían" in capsys.readouterr().out
    assert not (legacy / "situation.json").exists()
    assert main(["migrate"]) == 0
    assert (legacy / "situation.json").is_file()
    assert main(["migrate"]) == 0
    assert "No hay situaciones antiguas" in capsys.readouterr().out


REAL_SITUATION = Path(__file__).resolve().parent.parent / "situations" / "raceengineersarguments"


@pytest.mark.skipif(not REAL_SITUATION.is_dir(), reason="real user data not present")
def test_migrating_a_temp_copy_of_the_real_situation_leaves_it_byte_identical(
    data_root: Path,
) -> None:
    """Read-only access to the real data: it is copied to a temp root before migrating."""
    copy = data_root / "situations" / "raceengineersarguments"
    shutil.copytree(REAL_SITUATION, copy)
    before_real = digest_tree(REAL_SITUATION)
    before_copy = digest_tree(copy)

    migrate_legacy(DataLayout(data_root))
    after = digest_tree(copy)

    assert all(after[name] == value for name, value in before_copy.items())
    assert "situation.json" in after and "runs/r000-legacy/briefings.json" in after
    assert digest_tree(REAL_SITUATION) == before_real
    assert migrate_legacy(DataLayout(data_root)).migrated == []
