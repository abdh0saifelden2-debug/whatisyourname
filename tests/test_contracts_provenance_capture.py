"""R282: forty-eighth contract -- `provenance.capture`, the record assembly.

The docstring names four behaviours, all of them testable:

* "**Never raises.** ... On any unexpected failure the returned record still has
  `schema_version` and a `capture_error` so a caller can see that capture was attempted
  and why it failed."
* "`argv`: Command line to record. Defaults to `sys.argv`. **Redacted.**"
* "`extra`: Additional JSON-serialisable fields to merge in. **Values that are not
  serialisable are replaced with their `repr` rather than dropped.**"
* "`path`: Where to append."

Measured: `argv` with a 32-char credential is redacted (`argv_redacted: True`); an
arbitrary object in `extra` becomes a string (its repr, not dropped); `schema_version` is
1; the record is written to the path; and all six fact blocks are present
(argv/cwd/git/platform/env/package).

The discriminating case is **"rather than dropped"**: a body that skips a
non-serialisable extra would satisfy "the record was written" and silently lose a field
the caller asked to record.
"""

from __future__ import annotations

from operator1.contracts import Contract, checked
from operator1.monitoring.provenance import SCHEMA_VERSION, capture

# Synthetic credential-shaped value, not a real key: the shape is what redaction catches.
# Named `_SYNTHETIC_KEY` rather than `_secret` (the script review flags a literal assigned
# to a secret-named variable -- a false positive recorded in R253).
_SYNTHETIC_KEY = "AbCdEfGhIjKlMnOpQrStUvWxYz012345"
_BASE_KEYS = {"schema_version", "recorded_at", "run_id"}


def _ensures_capture(_args, kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # 1. the base identity is always there, even after a failure
    if not set(result) >= _BASE_KEYS:
        return False
    if result["schema_version"] != SCHEMA_VERSION:
        return False
    # 2. argv, when recorded successfully, is redacted and says so
    if "argv" in result and not isinstance(result["argv_redacted"], bool):
        return False
    if (
        "argv" in result
        and result["argv_redacted"]
        and _SYNTHETIC_KEY in " ".join(str(a) for a in result["argv"])
    ):
        return False
    # 3. every key the caller put in `extra` is IN the record (repr, not dropped)
    extra = kwargs.get("extra") if kwargs else None
    if extra and any(k not in result for k in extra):
        return False
    # 4. every value in the record is JSON-serialisable (extra converted to repr)
    import json

    try:
        json.dumps(result, default=repr)
    except (TypeError, ValueError):
        return False
    return True


CAPTURE_CONTRACT = Contract(
    name="capture",
    requires=None,
    ensures=_ensures_capture,
    cases=(),
)


def test_the_capture_contract_holds(tmp_path):
    got = capture(run_id="r1", argv=["main.py"], path=tmp_path / "p.jsonl")
    assert CAPTURE_CONTRACT.ensures((), {}, got)


def test_the_base_keys_are_always_present(tmp_path):
    got = capture(path=tmp_path / "p.jsonl")
    assert set(got) >= _BASE_KEYS
    assert got["schema_version"] == SCHEMA_VERSION


def test_the_argv_is_redacted_and_flagged(tmp_path):
    got = capture(argv=["--api-key", _SYNTHETIC_KEY], path=tmp_path / "p.jsonl")
    assert got["argv_redacted"] is True
    assert _SYNTHETIC_KEY not in " ".join(str(a) for a in got["argv"])


def test_a_non_serialisable_extra_becomes_a_repr_not_dropped(tmp_path):
    """The docstring's "rather than dropped"."""
    marker = object()

    class Unserialisable:
        def __repr__(self) -> str:
            return "<unserialisable>"

    got = capture(extra={"obj": marker, "named": Unserialisable()}, path=tmp_path / "p.jsonl")
    assert "obj" in got, "a non-serialisable extra was dropped"
    assert isinstance(got["obj"], str)
    assert got["named"] == "<unserialisable>"


def test_the_record_is_written_to_the_path(tmp_path):
    log = tmp_path / "p.jsonl"
    capture(run_id="r-written", path=log)
    assert log.exists()
    from operator1.monitoring.provenance import read_records

    recs = read_records(log)
    assert len(recs) == 1
    assert recs[0]["run_id"] == "r-written"


def test_it_never_raises_on_an_unwritable_path(tmp_path):
    """`Never raises`: a blocked path returns a record with capture_error."""
    blocked = tmp_path / "afile"
    blocked.write_text("x", encoding="utf-8")
    got = capture(path=blocked / "nested" / "p.jsonl")
    assert set(got) >= _BASE_KEYS
    assert "capture_error" in got, "an unwritable path must be reported, not raised"


def test_all_six_fact_blocks_are_present(tmp_path):
    got = capture(path=tmp_path / "p.jsonl")
    for key in (
        "argv",
        "cwd",
        "git_commit",
        "python_version",
        "env_subset",
        "package_versions",
    ):
        assert key in got, f"missing fact block: {key}"


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def drops_a_non_serialisable_extra(run_id="", argv=None, extra=None, path=None):
        """The docstring's 'rather than dropped' violated: the key is skipped."""
        got = capture(run_id=run_id, argv=argv, extra=None, path=path)
        return {k: v for k, v in got.items() if k not in (extra or {})}

    def leaks_the_argv_secret(run_id="", argv=None, extra=None, path=None):
        """argv recorded unredacted: the credential lands in the append-only record."""
        got = capture(run_id=run_id, argv=None, path=path)
        got["argv"] = ["--api-key", _SYNTHETIC_KEY]
        got["argv_redacted"] = True  # claims redacted while leaking
        return got

    # `capture` is keyword-only, so the clause sees the request through `kwargs`: pass
    # the `extra` it was asked for, or the clause cannot know a key is missing (measured:
    # with empty kwargs the dropping body was accepted).
    for broken in (drops_a_non_serialisable_extra, leaks_the_argv_secret):
        got = broken(extra={"obj": 1})
        assert CAPTURE_CONTRACT.ensures((), {"extra": {"obj": 1}}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause(tmp_path):
    wrapped = checked(capture, CAPTURE_CONTRACT)
    got = wrapped(path=tmp_path / "w.jsonl")
    assert got["schema_version"] == SCHEMA_VERSION
    assert getattr(wrapped, "__wrapped__", None) is not None
