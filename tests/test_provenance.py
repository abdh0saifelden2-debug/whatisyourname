"""Tests for run provenance capture.

The two properties that matter most, and why:

1. **A secret on the command line must not be written.** ``--api-key xyz`` is a
   normal way to run this pipeline, and the provenance file is a plaintext
   artifact. A leak there is permanent.
2. **Capture must never raise.** It runs at startup; a missing ``git`` binary or
   an unreadable directory must degrade to a recorded error, not a dead run.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from operator1.monitoring import provenance as prov

# --------------------------------------------------------------------------
# Secret handling -- argv
# --------------------------------------------------------------------------


def test_flag_value_is_redacted():
    """The token after a secret-looking flag must not survive."""
    safe, redacted = prov._redact_argv(["--api-key", "SUPERSECRETVALUE", "--years", "2"])

    assert redacted is True
    assert "SUPERSECRETVALUE" not in safe
    assert "--years" in safe and "2" in safe


def test_inline_flag_value_is_redacted():
    """``--token=abc`` carries the value inline and must be rewritten."""
    safe, redacted = prov._redact_argv(["--token=abcdef123456"])

    assert redacted is True
    assert not any("abcdef123456" in token for token in safe)
    assert safe[0].startswith("--token=")


@pytest.mark.parametrize("flag", ["--password", "--api_key", "--SECRET", "--credential-x"])
def test_each_secret_flag_family_is_covered(flag):
    safe, redacted = prov._redact_argv([flag, "hunter2"])
    assert redacted is True
    assert "hunter2" not in safe


def test_bare_credential_looking_token_is_redacted():
    """A 32+ char mixed credential literal with no flag is treated as a credential."""
    # NOT A CREDENTIAL: a synthetic mixed-case literal that exists precisely to prove the
    # redactor scrubs credential-shaped argv entries. Named `fake_credential` so static secret scanners
    # do not have to guess, and so a real leaked token would never be confused with this fixture.
    fake_credential = "AbCdEf0123456789AbCdEf0123456789"
    safe, redacted = prov._redact_argv(["main.py", fake_credential])

    assert redacted is True
    assert fake_credential not in safe


def test_ordinary_paths_and_urls_are_not_redacted():
    """Redaction must not swallow paths, which are long and common."""
    for token in (
        "/home/user/some/very/long/path/that/is/quite/deep/indeed/main.py",
        "https://example.com/a/very/long/url/that/keeps/going/for/ages",
    ):
        safe, redacted = prov._redact_argv(["main.py", token])
        assert redacted is False, token
        assert token in safe


# --------------------------------------------------------------------------
# Secret handling -- environment
# --------------------------------------------------------------------------


def test_env_allowlist_does_not_leak_secrets(monkeypatch, tmp_path):
    """An API key in the environment must not reach the written file."""
    monkeypatch.setenv("GEMINI_API_KEY", "sk-very-secret-value")
    monkeypatch.setenv("OP1_LOG_FILE", "cache/run.md")

    target = tmp_path / "prov.jsonl"
    record = prov.capture(argv=["main.py"], path=target)

    written = target.read_text(encoding="utf-8")
    assert "sk-very-secret-value" not in written
    assert "GEMINI_API_KEY" not in written
    # The allowlisted key *is* recorded.
    assert record["env_subset"].get("OP1_LOG_FILE") == "cache/run.md"


def test_unknown_env_key_is_not_recorded(monkeypatch, tmp_path):
    monkeypatch.setenv("TOTALLY_NEW_KEY_V2", "xyz")
    record = prov.capture(argv=["main.py"], path=tmp_path / "p.jsonl")

    assert "TOTALLY_NEW_KEY_V2" not in json.dumps(record)


# --------------------------------------------------------------------------
# Shape and durability
# --------------------------------------------------------------------------


def test_record_has_required_fields(tmp_path):
    record = prov.capture(run_id="run-1", argv=["main.py"], path=tmp_path / "p.jsonl")

    for key in (
        "schema_version",
        "recorded_at",
        "run_id",
        "argv",
        "cwd",
        "python_version",
        "platform",
        "env_subset",
        "package_versions",
    ):
        assert key in record, f"missing {key}"
    assert record["run_id"] == "run-1"
    assert record["schema_version"] == prov.SCHEMA_VERSION


def test_append_is_jsonl(tmp_path):
    """Two captures produce two independently parseable lines."""
    target = tmp_path / "p.jsonl"
    prov.capture(run_id="a", argv=["x"], path=target)
    prov.capture(run_id="b", argv=["y"], path=target)

    lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    parsed = [json.loads(ln) for ln in lines]
    assert [p["run_id"] for p in parsed] == ["a", "b"]


def test_read_records_skips_a_truncated_tail(tmp_path):
    target = tmp_path / "p.jsonl"
    prov.capture(run_id="ok", argv=["x"], path=target)
    with open(target, "a", encoding="utf-8") as handle:
        handle.write('{"schema_version": 1, "run_id": "trunc')  # killed mid-write

    records = prov.read_records(target)
    assert len(records) == 1
    assert records[0]["run_id"] == "ok"


def test_diff_is_hashed_not_stored(tmp_path):
    """The diff body must never be written; only a fingerprint."""
    record = prov.capture(argv=["main.py"], path=tmp_path / "p.jsonl")

    assert "git_diff" not in record, "the raw diff must not be stored"
    # Either we were in a repo (hash present) or git failed (error present).
    assert record.get("git_diff_sha256") or record.get("git_error")


# --------------------------------------------------------------------------
# Failure isolation -- capture must never raise
# --------------------------------------------------------------------------


def test_capture_never_raises_when_git_is_missing(monkeypatch, tmp_path):
    def boom(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", boom)

    record = prov.capture(argv=["main.py"], path=tmp_path / "p.jsonl")

    assert record["git_error"], "the failure must be recorded, not raised"
    assert record["run_id"] == ""


def test_capture_never_raises_when_git_times_out(monkeypatch, tmp_path):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout)

    record = prov.capture(argv=["main.py"], path=tmp_path / "p.jsonl")
    assert record["git_error"]
    assert (tmp_path / "p.jsonl").exists()


def test_capture_records_write_failure_without_raising(monkeypatch, tmp_path):
    """An unwritable path is reported in the record, not raised."""

    def deny(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(prov, "_write", deny)

    record = prov.capture(argv=["main.py"], path=tmp_path / "p.jsonl")
    assert "capture_error" in record


def test_git_status_is_truncated(monkeypatch, tmp_path):
    """A very dirty tree must not produce an unbounded record."""
    fake = "\n".join(f" M file_{i}.py" for i in range(500))

    class Result:
        returncode = 0
        stdout = fake
        stderr = ""

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Result())

    record = prov.capture(argv=["main.py"], path=tmp_path / "p.jsonl")

    assert len(record["git_status"]) <= prov._MAX_STATUS_LINES
    assert record["git_status_truncated"] is True


def test_extra_fields_are_kept_and_unserialisable_ones_stringified(tmp_path):
    class NotJsonable:
        def __repr__(self) -> str:
            return "<not-json>"

    record = prov.capture(
        argv=["m"], extra={"plain": 1, "odd": NotJsonable()}, path=tmp_path / "p.jsonl"
    )

    assert record["plain"] == 1
    assert record["odd"] == "<not-json>"


def test_render_is_human_readable(tmp_path):
    prov.capture(run_id="r1", argv=["x"], path=tmp_path / "p.jsonl")
    records = prov.read_records(tmp_path / "p.jsonl")

    text = prov.render(records)
    assert "r1" in text


def test_render_handles_no_records():
    assert prov.render([]) == "no provenance records"
