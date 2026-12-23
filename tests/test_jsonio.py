"""Tolerant reads, atomic writes and append-only logs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.storage.jsonio import append_jsonl, read_json_tolerant, write_json_atomic


def test_read_returns_data_for_valid_json(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    target.write_text('{"x": 1}', encoding="utf-8")
    assert read_json_tolerant(target) == ({"x": 1}, None)


def test_read_reports_corrupt_json_without_raising(tmp_path: Path) -> None:
    target = tmp_path / "bad.json"
    target.write_text("{not json", encoding="utf-8")
    data, warning = read_json_tolerant(target)
    assert data is None
    assert warning and "bad.json" in warning


def test_read_reports_a_missing_file(tmp_path: Path) -> None:
    data, warning = read_json_tolerant(tmp_path / "nope.json")
    assert data is None and warning


def test_read_reports_invalid_utf8(tmp_path: Path) -> None:
    target = tmp_path / "bin.json"
    target.write_bytes(b"\xff\xfe\x00\x80")
    data, warning = read_json_tolerant(target)
    assert data is None and warning


def test_write_json_atomic_roundtrips_and_keeps_accents(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "out.json"
    write_json_atomic(target, {"name": "Álvaro"})
    assert "Álvaro" in target.read_text(encoding="utf-8")
    assert json.loads(target.read_text(encoding="utf-8")) == {"name": "Álvaro"}


def test_write_json_atomic_leaves_no_temp_files(tmp_path: Path) -> None:
    write_json_atomic(tmp_path / "out.json", {"a": 1})
    assert [p.name for p in tmp_path.iterdir()] == ["out.json"]


def test_write_json_atomic_keeps_the_old_file_when_serialization_fails(tmp_path: Path) -> None:
    target = tmp_path / "out.json"
    write_json_atomic(target, {"ok": True})

    class Unserializable:
        def __str__(self) -> str:
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        write_json_atomic(target, {"bad": Unserializable()})
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    assert [p.name for p in tmp_path.iterdir()] == ["out.json"]


def test_append_jsonl_appends_one_object_per_line(tmp_path: Path) -> None:
    target = tmp_path / "events" / "log.jsonl"
    append_jsonl(target, {"n": 1})
    append_jsonl(target, {"n": 2, "t": "ñ"})
    lines = target.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [{"n": 1}, {"n": 2, "t": "ñ"}]
