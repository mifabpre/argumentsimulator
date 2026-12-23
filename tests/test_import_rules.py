"""Architecture rules enforced by reading the source."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
ALLOWED = {Path("llm") / "opencode_adapter.py"}


def _imports_opencode(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name == "opencode" or alias.name.startswith("opencode.") for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "opencode" or node.module.startswith("opencode."):
                return True
    return False


def test_only_the_adapter_imports_the_opencode_sdk() -> None:
    offenders = [
        path.relative_to(SRC)
        for path in SRC.rglob("*.py")
        if _imports_opencode(path) and path.relative_to(SRC) not in ALLOWED
    ]
    assert offenders == []


def test_the_adapter_talks_http_and_does_not_need_the_sdk() -> None:
    adapter = SRC / "llm" / "opencode_adapter.py"
    assert not _imports_opencode(adapter)
    assert "http.client" in adapter.read_text(encoding="utf-8")


def test_the_fake_runtime_never_imports_the_sdk() -> None:
    fake = SRC / "llm" / "fake.py"
    assert fake.exists()
    assert not _imports_opencode(fake)


def test_domain_style_modules_do_not_import_the_sdk_transitively_by_name() -> None:
    # The port and parsing modules must stay SDK-free so tests never need the SDK.
    for name in ("port.py", "parsing.py", "fake.py"):
        assert not _imports_opencode(SRC / "llm" / name)


# --- layering (Phase 2) -------------------------------------------------------------------


def _project_imports(path: Path) -> set[str]:
    """Top-level ``src`` sub-packages/modules a file imports (absolute or relative)."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    package_parts = path.relative_to(SRC).parent.parts
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[: len(package_parts) - (node.level - 1)]
                parts = [*base, *(node.module.split(".") if node.module else [])]
                if parts:
                    found.add(parts[0])
            elif node.module and node.module.split(".")[0] == "src":
                rest = node.module.split(".")[1:]
                if rest:
                    found.add(rest[0])
    return found


def _package_files(name: str) -> list[Path]:
    return sorted((SRC / name).rglob("*.py"))


def test_domain_imports_nothing_from_the_rest_of_the_project() -> None:
    for path in _package_files("domain"):
        assert _project_imports(path) <= {"domain"}, path


def test_storage_only_imports_domain_and_errors() -> None:
    for path in _package_files("storage"):
        assert _project_imports(path) <= {"storage", "domain", "errors"}, path


def test_services_never_import_the_ui_or_the_old_modules() -> None:
    forbidden = {"main", "ui", "opencode_client", "models"}
    for path in _package_files("services"):
        assert not (_project_imports(path) & forbidden), path


def test_only_the_ui_modules_read_stdin_or_print() -> None:
    allowed: set[str] = set()
    for path in SRC.rglob("*.py"):
        if path.name in allowed and path.parent == SRC:
            continue
        if path.relative_to(SRC).parts[0] == "ui":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        calls = [
            node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        ]
        assert "print" not in calls and "input" not in calls, path


def test_persistence_goes_through_the_atomic_writers() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.relative_to(SRC) == Path("storage") / "jsonio.py":
            continue
        text = path.read_text(encoding="utf-8-sig")
        if ".write_text(" in text or ".write_bytes(" in text or "json.dump(" in text:
            offenders.append(path.relative_to(SRC))
    assert offenders == []
