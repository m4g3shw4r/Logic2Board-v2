"""Mechanical Layer Boundary Import Contracts (Decision D9).

Verifies 4 strict architectural boundaries across the codebase via Python's AST:
1. emit -> library boundary: No file in src/emit/ except src/emit/library_bridge.py
   may import from src.library.
2. verification !-> emit independence: No file in src/verification/ may import from src.emit.
3. reviewer !-> emit independence: No file in src/reviewer/ may import from src.emit.
4. fabs !-> emit independence: No file in src/fabs/ may import from src.emit.
"""
from __future__ import annotations

import ast
from pathlib import Path


def check_import_contracts(src_root: Path | str = Path("src")) -> list[str]:
    """Parse all Python files under src_root and enforce architectural import boundaries.

    Returns a list of violation description strings. Returns an empty list if clean.
    """
    root = Path(src_root)
    violations: list[str] = []

    for file_path in sorted(root.rglob("*.py")):
        try:
            content = file_path.read_text(encoding="utf-8")
            tree = ast.parse(content, filename=str(file_path))
        except Exception as exc:
            violations.append(f"Could not parse {file_path}: {exc}")
            continue

        rel_path = file_path.as_posix()

        for node in ast.walk(tree):
            imported_modules: list[str] = []
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_modules.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported_modules.append(node.module)

            for mod in imported_modules:
                # Contract 1: emit -> library boundary
                # Only src/emit/library_bridge.py may import from src.library
                if "src/emit" in rel_path and file_path.name != "library_bridge.py":
                    if mod == "src.library" or mod.startswith("src.library.") or mod == "library" or mod.startswith("library."):
                        violations.append(
                            f"[Contract 1 Violation] {rel_path}:{getattr(node, 'lineno', '?')} "
                            f"imports '{mod}'. Only src/emit/library_bridge.py may access src.library."
                        )

                # Contract 2: verification !-> emit independence
                if "src/verification" in rel_path:
                    if mod == "src.emit" or mod.startswith("src.emit.") or mod == "emit" or mod.startswith("emit."):
                        violations.append(
                            f"[Contract 2 Violation] {rel_path}:{getattr(node, 'lineno', '?')} "
                            f"imports '{mod}'. Verification gates must remain completely independent of src.emit."
                        )

                # Contract 3: reviewer !-> emit independence
                if "src/reviewer" in rel_path:
                    if mod == "src.emit" or mod.startswith("src.emit.") or mod == "emit" or mod.startswith("emit."):
                        violations.append(
                            f"[Contract 3 Violation] {rel_path}:{getattr(node, 'lineno', '?')} "
                            f"imports '{mod}'. Reviewer must remain completely independent of src.emit."
                        )

                # Contract 4: fabs !-> emit independence
                if "src/fabs" in rel_path:
                    if mod == "src.emit" or mod.startswith("src.emit.") or mod == "emit" or mod.startswith("emit."):
                        violations.append(
                            f"[Contract 4 Violation] {rel_path}:{getattr(node, 'lineno', '?')} "
                            f"imports '{mod}'. Fab verification must remain completely independent of src.emit."
                        )

    return violations


if __name__ == "__main__":
    v = check_import_contracts()
    if not v:
        print("All architectural import contracts satisfied (0 violations).")
    else:
        print(f"Found {len(v)} import contract violations:")
        for item in v:
            print(" -", item)
