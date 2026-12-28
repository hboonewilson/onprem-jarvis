"""Every name a script imports from `onprem_jarvis` must still exist there.

The scripts under `scripts/` are run by hand from the runbooks, on a host, and
no unit test executes them. A refactor that moves a function therefore leaves
them broken without turning anything red: `gateway-probe.py`, slice 2's exit
test, failed with an `ImportError` on the GPU host on 2026-11-24 because
`parse_env_file` had moved from `bridge/config.py` to `core/env.py`.

The check is static on both sides. The imports are read from each script's
syntax tree and looked up in the syntax tree of the module they name, so no
script is executed and nothing is imported. That matters because several
scripts import from `speech_worker`, whose modules need torch and numpy, and
those exist only in the speech install's interpreter.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

import pytest

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
SCRIPTS_DIR: Final = REPO_ROOT / "scripts"
SRC_DIR: Final = REPO_ROOT / "src"
PACKAGE: Final = "onprem_jarvis"


def _module_file(module: str) -> Path | None:
    """Find the source file of a dotted module under `src/`.

    Returns:
        The module's file, or its package's `__init__.py`, or None if neither exists.
    """
    base = SRC_DIR.joinpath(*module.split("."))
    candidates = (base.with_suffix(".py"), base / "__init__.py")
    return next((path for path in candidates if path.is_file()), None)


def _top_level_names(source: Path) -> set[str]:
    """Collect the names a module binds at its top level.

    Returns:
        Every function, class, assigned name and imported name defined there.
    """
    names: set[str] = set()
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def _package_imports() -> list[tuple[str, str, str]]:
    """List every `from onprem_jarvis... import name` in the scripts.

    Returns:
        One `(script name, module, imported name)` triple per imported name.
    """
    found: list[tuple[str, str, str]] = []
    for script in sorted(SCRIPTS_DIR.glob("*.py")):
        for node in ast.walk(ast.parse(script.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or node.module is None:
                continue
            if node.module.split(".")[0] != PACKAGE:
                continue
            found.extend((script.name, node.module, alias.name) for alias in node.names)
    return found


def test_scripts_import_from_package_at_least_once() -> None:
    assert _package_imports(), f"no {PACKAGE} imports found under {SCRIPTS_DIR}"


@pytest.mark.parametrize(("script", "module", "name"), _package_imports())
def test_script_import_from_package_resolves(script: str, module: str, name: str) -> None:
    source = _module_file(module)

    assert source is not None, f"scripts/{script} imports from {module}, which does not exist"
    is_submodule = _module_file(f"{module}.{name}") is not None
    assert is_submodule or name in _top_level_names(source), (
        f"scripts/{script} imports {name} from {module}, which no longer defines it. "
        f"Find where {name} moved to and update the import."
    )
