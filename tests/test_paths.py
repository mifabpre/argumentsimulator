"""Slug validation and path-safe joins."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.errors import InvalidInput
from src.storage.paths import DataLayout, safe_join, slugify, validate_slug


@pytest.mark.parametrize(
    "bad",
    ["..", "a/b", "a\\b", "C:x", "/abs", "con", "CON", "nul", "com1", "lpt9", "", "a" * 65, "-a", "a-",
     "A", "a b", ".hidden", "a..b"],
)
def test_validate_slug_rejects_unsafe_values(bad: str) -> None:
    with pytest.raises(InvalidInput):
        validate_slug(bad)


@pytest.mark.parametrize("good", ["elena-marchetti", "a", "x1", "raceengineersarguments", "a" * 64])
def test_validate_slug_accepts_safe_values(good: str) -> None:
    assert validate_slug(good) == good


def test_validate_slug_rejects_non_strings() -> None:
    with pytest.raises(InvalidInput):
        validate_slug(None)  # type: ignore[arg-type]


def test_slugify_folds_accents_and_separators() -> None:
    assert slugify("  Álvaro Ruiz!! ") == "alvaro-ruiz"
    assert slugify("Carrera de Mónaco") == "carrera-de-monaco"


def test_slugify_truncates_to_64_without_trailing_hyphen() -> None:
    result = slugify("a" * 63 + " b")
    assert len(result) <= 64
    assert not result.endswith("-")
    validate_slug(result)


@pytest.mark.parametrize("empty", ["", "   ", "!!!", "---"])
def test_slugify_raises_when_nothing_is_left(empty: str) -> None:
    with pytest.raises(InvalidInput):
        slugify(empty)


def test_safe_join_stays_inside_root(tmp_path: Path) -> None:
    result = safe_join(tmp_path, "a", "b.json")
    assert result.is_relative_to(tmp_path.resolve())


@pytest.mark.parametrize("parts", [("..", "x"), ("a", "..", "..", "x"), ("..\\x",)])
def test_safe_join_rejects_escapes(tmp_path: Path, parts: tuple[str, ...]) -> None:
    with pytest.raises(InvalidInput):
        safe_join(tmp_path / "root", *parts)


def test_safe_join_rejects_an_absolute_part(tmp_path: Path) -> None:
    outside = Path(tmp_path.anchor) / "elsewhere"
    with pytest.raises(InvalidInput):
        safe_join(tmp_path, str(outside))


def test_data_layout_validates_every_component(tmp_path: Path) -> None:
    layout = DataLayout(tmp_path)
    assert layout.situation_dir("s1") == (tmp_path / "situations" / "s1").resolve()
    assert layout.private_file("s1", "pepe").name == "pepe.md"
    for call in (
        lambda: layout.situation_dir("../x"),
        lambda: layout.private_file("s1", "..\\x"),
        lambda: layout.cast_file("a/b"),
        lambda: layout.brief_path(".."),
    ):
        with pytest.raises(InvalidInput):
            call()
