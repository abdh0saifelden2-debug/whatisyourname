"""R277: forty-third contract -- `provenance._git_facts`, the truncation and hash rules.

Two rules from the module docstring and the constants next to them:

* "**The diff is hashed, not stored.** A `git diff` can be megabytes" -- and the hashed
  form is a sha256 (64 hex chars), with `git_diff_bytes` the FULL byte count and
  `git_diff_truncated` saying whether the hash covers a prefix (`_MAX_DIFF_BYTES` = 8 MB);
* "**Cap on stored `git status` lines.** A dirty tree with a deleted venv can emit
  thousands; the first 200 identify the shape of the change" (`_MAX_STATUS_LINES` = 200),
  with `git_status_truncated` saying whether the list was cut.

And the best-effort rule: the nine keys are ALWAYS present (measured), even outside a
repo, where `git_commit` is None and `git_error` is set.

The discriminating case is "the diff is not stored": a body putting the raw diff text
under a key would pass "a sha is present" for small diffs and leak a megabyte of patch
into the append-only record.
"""

from __future__ import annotations

import re

from operator1.contracts import Contract, ContractViolation, checked
from operator1.monitoring.provenance import (
    _MAX_DIFF_BYTES,
    _MAX_STATUS_LINES,
    _git_facts,
)

_REQUIRED_KEYS = {
    "git_commit",
    "git_branch",
    "git_dirty",
    "git_status",
    "git_status_truncated",
    "git_diff_sha256",
    "git_diff_bytes",
    "git_diff_truncated",
    "git_error",
}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _ensures_git_facts(_args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # 1. every key is always present, on any machine
    if set(result) != _REQUIRED_KEYS:
        return False
    # 2. the status list is capped and says whether it was cut
    if not isinstance(result["git_status"], list):
        return False
    if len(result["git_status"]) > _MAX_STATUS_LINES:
        return False
    # the flag may be true only when the list is AT the cap (it was cut there)
    if result["git_status_truncated"] and len(result["git_status"]) != _MAX_STATUS_LINES:
        return False
    # 3. a diff sha is 64 hex chars and the byte count is not negative
    sha = result["git_diff_sha256"]
    if sha is not None and not _SHA256.match(sha):
        return False
    if result["git_diff_bytes"] is not None and result["git_diff_bytes"] < 0:
        return False
    # 4. the raw diff is NEVER stored: no key holds a megabyte-scale patch
    return all(not isinstance(v, str) or len(v) <= 4000 for v in result.values())


GIT_CONTRACT = Contract(
    name="_git_facts",
    requires=None,
    ensures=_ensures_git_facts,
    cases=((),),
)


def test_the_git_facts_contract_holds():
    assert GIT_CONTRACT.check(_git_facts) == 1


def test_every_field_is_present_with_the_right_default_shape():
    f = _git_facts()
    assert set(f) == _REQUIRED_KEYS, set(f) ^ _REQUIRED_KEYS
    assert isinstance(f["git_status"], list)
    assert isinstance(f["git_status_truncated"], bool)
    assert isinstance(f["git_diff_truncated"], bool)


def test_the_diff_is_a_sha_not_the_patch():
    """The docstring: "the diff is hashed, not stored"."""
    f = _git_facts()
    sha = f["git_diff_sha256"]
    if sha is not None:
        assert _SHA256.match(sha), sha
    # no value in the record is a large patch body
    for key, value in f.items():
        if isinstance(value, str):
            assert len(value) < 1000, f"{key} is {len(value)} chars -- a patch stored?"


def test_the_status_list_is_capped_at_the_documented_number():
    f = _git_facts()
    assert len(f["git_status"]) <= _MAX_STATUS_LINES
    assert _MAX_STATUS_LINES == 200
    assert _MAX_DIFF_BYTES == 8 * 1024 * 1024


def test_the_cap_is_applied_to_a_large_status_list(monkeypatch):
    """Drive `_git_facts` with a fake `_run` returning 300 status lines: the cap and the
    flag must both bite (on this clean tree the real list is empty, so the cap is never
    exercised without this)."""
    from operator1.monitoring import provenance as pv

    lines = "\n".join(f"M file_{i}.py" for i in range(300))

    def fake_run(cmd, **_kwargs):
        if cmd[:2] == ["git", "rev-parse"] and "--abbrev-ref" not in cmd:
            return "deadbeef", ""
        if "--abbrev-ref" in cmd:
            return "main", ""
        if cmd[:2] == ["git", "status"]:
            return lines, ""
        return "", ""

    monkeypatch.setattr(pv, "_run", fake_run)
    f = pv._git_facts()
    assert len(f["git_status"]) == _MAX_STATUS_LINES, len(f["git_status"])
    assert f["git_status_truncated"] is True
    assert f["git_dirty"] is True


def test_the_truncation_flag_matches_the_cap():
    f = _git_facts()
    # if the flag is true, the list must be exactly at the cap (it was cut there)
    if f["git_status_truncated"]:
        assert len(f["git_status"]) == _MAX_STATUS_LINES
    else:
        assert len(f["git_status"]) < _MAX_STATUS_LINES


def test_the_contract_refuses_two_broken_bodies():
    def stores_the_raw_diff() -> dict:
        """Puts the patch body in the record: megabytes of append-only JSONL."""
        f = _git_facts()
        f["git_diff_text"] = "x" * 100_000
        return f

    def drops_a_missing_field() -> dict:
        """Omits `git_error`, which the best-effort rule says is always present."""
        f = _git_facts()
        del f["git_error"]
        return f

    for broken in (stores_the_raw_diff, drops_a_missing_field):
        try:
            GIT_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_git_facts, GIT_CONTRACT)
    f = wrapped()
    assert set(f) == _REQUIRED_KEYS
    assert getattr(wrapped, "__wrapped__", None) is _git_facts
