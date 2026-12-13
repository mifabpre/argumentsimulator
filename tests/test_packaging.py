"""Packaging: a non-editable install must contain every subpackage.

setuptools is not a runtime dependency of the venv, so the include patterns are matched
with ``fnmatch`` exactly as ``setuptools.find_packages`` does."""

from __future__ import annotations

import ast
import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"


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


# --- install and launch (Phase 10) ---------------------------------------------------------


def test_the_simulador_script_and_the_opencode_range_are_declared() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"] == {"simulador": "src.launch:main"}
    assert "opencode-py>=0.8.0,<0.9" in data["project"]["dependencies"]
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.strip() and not line.startswith("#")] == ["-e ."]


def test_the_lock_file_pins_opencode_and_python_313_is_selected() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    versions = {package["name"]: package["version"] for package in lock["package"]}
    assert versions["opencode-py"].startswith("0.8")
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.13"


def test_gitignore_and_gitattributes_rules() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".venv-simulador/" in ignore and "/settings.json" in ignore
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    for rule in ("*.bat text eol=crlf", "*.sh text eol=lf", "*.command text eol=lf"):
        assert rule in attributes


def test_leeme_has_both_parts_and_names_the_three_launchers() -> None:
    text = (ROOT / "LEEME.txt").read_text(encoding="utf-8")
    assert "Para quien instala".upper() in text.upper() and "Para quien usa el programa".upper() in text.upper()
    for launcher in ("Simulador.bat", "Simulador.command", "simulador.sh"):
        assert launcher in text


def test_no_string_literal_in_src_names_the_developer_venv_or_a_pip_command() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if ".venv\\Scripts" in node.value or "python.exe -m pip" in node.value:
                    offenders.append((path.relative_to(SRC), node.value))
    assert offenders == []


def test_the_sdk_import_message_is_plain_and_names_the_guide(monkeypatch) -> None:
    from src.config import AppConfig
    from src.llm import opencode_adapter

    monkeypatch.setattr(opencode_adapter, "Opencode", None)
    runtime = opencode_adapter.OpencodeRuntime(AppConfig()) if hasattr(opencode_adapter, "OpencodeRuntime") else None
    assert runtime is not None
    try:
        runtime.start()
    except opencode_adapter.OpencodeError as exc:
        message = str(exc)
    else:  # pragma: no cover
        raise AssertionError("start() must fail without the SDK")
    assert "LEEME.txt" in message
    for forbidden in (".venv", "Scripts", "pip", "python.exe"):
        assert forbidden not in message
