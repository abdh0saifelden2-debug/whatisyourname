"""Generate a Rust mirror tree: one Rust file per Python file (plan B).

The user's direction is file-for-file: every Python file in this repository
gets a Rust counterpart. This script produces the *scaffold* for that mirror
and tracks which files have been actually converted versus which are still
stubs.

It does NOT pretend to translate. What it does:

* mirrors the directory layout under ``rust/op1_core/src/``
* emits one ``.rs`` file per ``.py`` file
* extracts the module docstring as ``//!`` (Rust module docs)
* extracts classes as ``pub struct`` and functions as ``pub fn`` stubs whose
  bodies are ``todo!("...")``
* records the original Python signature in a comment
* writes ``mod.rs`` files so the tree compiles as a module graph
* writes ``rust/MIRROR_MANIFEST.json`` mapping python -> rust plus a status
  (``converted`` / ``stub``)

Re-run this after editing a Python file; it will not overwrite a file whose
status is ``converted`` (hand-converted bodies must not be lost).
"""

from __future__ import annotations

import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC_ROOT = pathlib.Path("operator1")
RUST_ROOT = ROOT / "rust" / "op1_core" / "src" / "mirror"
MANIFEST = ROOT / "rust" / "MIRROR_MANIFEST.json"

SKIP_DIRS = {".venv", "cache", "__pycache__", ".serena", ".git"}


def python_files() -> list[pathlib.Path]:
    out: list[pathlib.Path] = []
    for p in ROOT.rglob("*.py"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        out.append(p.relative_to(ROOT))
    return sorted(out)


def rust_path_for(py: pathlib.Path) -> pathlib.Path:
    return RUST_ROOT / py.with_suffix(".rs")


def _docstring(node: ast.AST) -> str:
    d = (
        ast.get_docstring(node)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
        else None
    )
    if not d:
        return ""
    return d.strip()


def _py_signature(node: ast.FunctionDef) -> str:
    args = [a.arg for a in node.args.args]
    if node.args.vararg:
        args.append("*" + node.args.vararg.arg)
    args.extend(a.arg for a in node.args.kwonlyargs)
    if node.args.kwarg:
        args.append("**" + node.args.kwarg.arg)
    return f"def {node.name}({', '.join(args)})"


def _constant_value(node: ast.AST) -> str | None:
    """Best-effort literal for a module constant, as a comment."""
    try:
        return ast.literal_eval(node)[:1] and repr(ast.literal_eval(node))[:80]
    except Exception:
        return None


def scaffold_file(py_rel: pathlib.Path) -> tuple[str, dict]:
    """Return (rust_source, info) for one python file."""
    py_path = ROOT / py_rel
    text = py_path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        body = [f"//! MIRROR of {py_rel.as_posix()} -- source did not parse as Python."]
        return "\n".join(body) + "\n", {"status": "stub", "symbols": 0}

    modname = py_rel.with_suffix("").as_posix().replace("/", "::")
    lines: list[str] = []
    doc = _docstring(tree)
    lines.append(f"//! MIRROR of `{py_rel.as_posix()}`.")
    if doc:
        lines.extend(f"//! {ln}" for ln in doc.splitlines())
    lines.append("//!")
    lines.append("//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).")
    lines.append("")
    lines.append("#![allow(dead_code, unused_variables)]")
    lines.append("")
    lines.append("use pyo3::prelude::*;")
    lines.append("")
    n_sym = 0

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            n_sym += 1
            cd = _docstring(node)
            lines.append(f"/// {cd.splitlines()[0] if cd else 'Python class ' + node.name}")
            lines.append(f"pub struct {node.name} {{")
            lines.append("    // TODO: fields from the Python implementation")
            lines.append("}")
            lines.append("")
            methods = [
                b for b in node.body if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            if methods:
                lines.append(f"impl {node.name} {{")
                for b in methods:
                    n_sym += 1
                    lines.append(f"    /// python: {_py_signature(b)}")
                    lines.append(
                        f"    pub fn r_{b.name}(&self) -> pyo3::PyResult<()> "
                        f'{{ todo!("port {py_rel.as_posix()}::{node.name}.{b.name}") }}'
                    )
                lines.append("}")
                lines.append("")

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            n_sym += 1
            fd = _docstring(node)
            if fd:
                lines.append(f"/// {fd.splitlines()[0]}")
            lines.append(f"/// python: {_py_signature(node)}")
            lines.append(
                f"pub fn r_{node.name}() -> pyo3::PyResult<()> "
                f'{{ todo!("port {py_rel.as_posix()}::{node.name}") }}'
            )
            lines.append("")

    if n_sym == 0:
        lines.append(f"// no functions or classes in {py_rel.as_posix()} (data / re-export module)")

    return "\n".join(lines) + "\n", {"status": "stub", "symbols": n_sym, "module": modname}


def main() -> int:
    files = python_files()
    manifest: dict[str, dict] = {}
    if MANIFEST.exists():
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    written = skipped = 0
    for py_rel in files:
        key = py_rel.as_posix()
        rs_rel = rust_path_for(py_rel)
        entry = manifest.get(key, {})
        if entry.get("status") == "converted":
            skipped += 1
            continue
        src, info = scaffold_file(py_rel)
        rs_rel.parent.mkdir(parents=True, exist_ok=True)
        rs_rel.write_text(src, encoding="utf-8")
        manifest[key] = {
            "rust": rs_rel.relative_to(ROOT).as_posix(),
            **info,
        }
        written += 1

    # mod.rs per directory so the tree wires as a module graph
    dirs = {p.parent for p in (RUST_ROOT).rglob("*.rs")} if RUST_ROOT.exists() else set()
    for d in sorted(dirs):
        children = sorted(p for p in d.iterdir() if p.suffix == ".rs" and p.name != "mod.rs")
        subdirs = sorted(p for p in d.iterdir() if p.is_dir())
        if not children and not subdirs:
            continue
        lines = ["//! Auto-generated module wiring for the Rust mirror."]
        lines.extend(f"pub mod {sub.name};" for sub in subdirs)
        lines.extend(f"pub mod {c.stem};" for c in children)
        (d / "mod.rs").write_text("\n".join(lines) + "\n", encoding="utf-8")

    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"mirror: {len(files)} python files; wrote {written} rust stubs, kept {skipped} converted"
    )
    print(f"manifest: {MANIFEST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
