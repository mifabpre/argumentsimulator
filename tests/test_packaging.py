"""Packaging: a non-editable install must contain every subpackage.

setuptools is not a runtime dependency of the venv, so the include patterns are matched
with ``fnmatch`` exactly as ``setuptools.find_packages`` does."""

from __future__ import annotations

import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_pyproject_discovers_every_subpackage() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    setuptools_config = config["tool"]["setuptools"]
    assert "packages" not in setuptools_config or setuptools_config["packages"] != ["src"]
    find = setuptools_config["packages"]["find"]

    on_disk = {
        ".".join(path.parent.relative_to(ROOT).parts)
        for path in (ROOT / "src").rglob("__init__.py")
    }
    # setuptools matches the dotted package names against the include/exclude patterns.
    found = {
        name
        for name in on_disk
        if any(fnmatchcase(name, pattern) for pattern in find["include"])
        and not any(fnmatchcase(name, pattern) for pattern in find.get("exclude", ()))
    }
    assert found == on_disk
    assert {"src", "src.domain", "src.storage", "src.llm", "src.services"} <= found
    assert not any(name.startswith("tests") for name in found)


def test_every_source_folder_with_modules_is_a_package() -> None:
    for folder in (ROOT / "src").rglob("*"):
        if folder.is_dir() and folder.name != "__pycache__" and list(folder.glob("*.py")):
            assert (folder / "__init__.py").is_file(), f"{folder} is missing __init__.py"
