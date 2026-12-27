#!/usr/bin/env python3
"""Security-focused AST sweep over every Python file.

WHY THIS IS A SEPARATE PASS FROM THE CORRECTNESS SCAN
-----------------------------------------------------
`skill_review.py` finds silent handlers and dead values. `fn_inventory`/`uncalled`
find unreachable code. None of them ask: does this code hand untrusted input to
an interpreter, a shell, a deserialiser, or a filesystem path?

Every check below is a SINK, not a verdict. A sink with a literal argument is
fine; a sink fed by runtime data is a hypothesis that needs a source traced to it.
The output is therefore (sink, line, argument-shape) -- never "vulnerable".
"""

from __future__ import annotations

import ast
import collections
import json
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
SKIP = {".git", ".venv", "cache", "__pycache__", ".alphacode"}

#: call name -> (severity, what it means)
SINKS: dict[str, tuple[str, str]] = {
    "eval": ("high", "arbitrary code execution"),
    "exec": ("high", "arbitrary code execution"),
    "compile": ("medium", "code compilation"),
    "__import__": ("medium", "dynamic import"),
    "pickle.load": ("high", "arbitrary code execution on load"),
    "pickle.loads": ("high", "arbitrary code execution on load"),
    "yaml.load": ("high", "arbitrary object construction unless SafeLoader"),
    "marshal.loads": ("high", "arbitrary code execution"),
    "os.system": ("high", "shell injection"),
    "os.popen": ("high", "shell injection"),
    "subprocess.call": ("medium", "shell injection if shell=True"),
    "subprocess.run": ("medium", "shell injection if shell=True"),
    "subprocess.Popen": ("medium", "shell injection if shell=True"),
    "subprocess.check_output": ("medium", "shell injection if shell=True"),
    "os.remove": ("low", "path traversal if argument is user data"),
    "os.unlink": ("low", "path traversal if argument is user data"),
    "shutil.rmtree": ("medium", "recursive delete, path traversal"),
    "open": ("low", "path traversal if path is user data"),
    "requests.get": ("low", "SSRF if URL is user data"),
    "requests.post": ("low", "SSRF if URL is user data"),
    "urllib.request.urlopen": ("low", "SSRF if URL is user data"),
}

#: names that usually indicate the argument is NOT attacker-controlled
SAFE_NAME_HINTS = ("literal", "const", "static", "_PATH", "CONFIG", "ROOT", "HERE")


def dotted(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def scan(path: pathlib.Path) -> list[dict]:
    try:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    lines = src.splitlines()
    out: list[dict] = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        name = dotted(n.func)
        if name not in SINKS:
            continue
        sev, why = SINKS[name]
        # shell=True is its own escalation
        if name.startswith("subprocess."):
            for kw in n.keywords:
                if kw.arg == "shell" and not (
                    isinstance(kw.value, ast.Constant) and kw.value.value is False
                ):
                    sev, why = "high", "subprocess with shell=True"
        args = ", ".join(dotted(a)[:60] for a in n.args[:2])
        dynamic = any(isinstance(a, (ast.Name, ast.Call, ast.Attribute)) for a in n.args[:1])
        if not dynamic:
            continue  # a literal argument is not a hypothesis worth reporting
        out.append(
            {
                "sink": name,
                "severity": sev,
                "meaning": why,
                "file": str(path.relative_to(REPO)),
                "line": n.lineno,
                "arg": args,
                "code": lines[n.lineno - 1].strip()[:120] if n.lineno <= len(lines) else "",
            }
        )
    return out


def main() -> int:
    files = [p for p in REPO.rglob("*.py") if not (set(p.parts) & SKIP)]
    findings: list[dict] = []
    for p in files:
        findings.extend(scan(p))
    by_sev = collections.Counter(f["severity"] for f in findings)
    by_sink = collections.Counter(f["sink"] for f in findings)
    print(f"files scanned : {len(files)}")
    print(f"dynamic-arg sinks: {len(findings)}")
    for sev in ("high", "medium", "low"):
        print(f"  {sev:6s}: {by_sev.get(sev, 0)}")
    print("\ntop sinks:")
    for k, v in by_sink.most_common(12):
        print(f"  {v:4d}  {k}")
    out = REPO / ".alphacode" / "inventory" / "sec_audit.json"
    out.write_text(json.dumps(findings, indent=1), encoding="utf-8")
    print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
