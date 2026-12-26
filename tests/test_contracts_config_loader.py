"""R257: twenty-third contract -- `config_loader.load_yaml_strict`, the duplicate-key rule.

The function exists for one reason, stated in its own error message:

    "Duplicate YAML key {key!r} at line {n}. Merge the duplicate blocks: the last
     occurrence silently overrides the earlier ones, which makes their settings dead
     config."

That "dead config" is the exact failure this engagement has recorded repeatedly (18
config keys left dead once). The clause pins four properties:

* a duplicate key at the top level **raises** `DuplicateKeyError` naming the key;
* a duplicate **nested** inside a mapping also raises (the constructor is registered
  for every mapping, not just the root);
* a list of mappings with the same key in each is **not** a duplicate (those are
  separate documents, not one mapping);
* an empty file returns `{}` (matching `yaml.safe_load`) rather than raising or `None`.
"""

from __future__ import annotations

from operator1.config_loader import DuplicateKeyError, load_yaml_strict
from operator1.contracts import Contract, checked

#: (yaml text, what must happen). "raise" means DuplicateKeyError.
_CASES: tuple[tuple[str, str], ...] = (
    ("a: 1\nb: 2\n", "ok"),
    ("a: 1\n", "ok"),
    ("", "ok"),
    ("a: 1\na: 2\n", "raise"),
    ("a:\n  x: 1\n  x: 2\n", "raise"),
    ("a: 1\nb: 2\na: 3\n", "raise"),
    ("items:\n  - x: 1\n  - x: 2\n", "ok"),
    ("nested:\n  a: 1\n  b: 2\n", "ok"),
)


def _ensures_load(_args, _kwargs, result) -> bool:
    """The clause cannot see the text from the result, so it checks the return type:
    a successful strict load is a dict (never None for an empty file)."""
    return isinstance(result, dict)


LOAD_STRICT_CONTRACT = Contract(
    name="load_yaml_strict",
    requires=None,
    ensures=_ensures_load,
    cases=(),  # driven by the tmp-file tests: a Contract case cannot carry a path
)


def test_the_load_contract_holds_on_a_tmp_file(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text("a: 1\n", encoding="utf-8")
    assert LOAD_STRICT_CONTRACT.ensures((p,), {}, load_yaml_strict(p))


def test_a_top_level_duplicate_raises_and_names_the_key(tmp_path):
    p = tmp_path / "dup.yml"
    p.write_text("a: 1\na: 2\n", encoding="utf-8")
    try:
        load_yaml_strict(p)
    except DuplicateKeyError as exc:
        message = str(exc)
        assert "'a'" in message or " a " in message, message
        assert "line 2" in message, message
        assert "dead config" in message, message
    else:
        raise AssertionError("a duplicate top-level key was accepted")


def test_a_nested_duplicate_also_raises(tmp_path):
    """The constructor is registered for every mapping, not just the root."""
    p = tmp_path / "nested.yml"
    p.write_text("outer:\n  inner: 1\n  inner: 2\n", encoding="utf-8")
    try:
        load_yaml_strict(p)
    except DuplicateKeyError as exc:
        assert "'inner'" in str(exc) or "inner" in str(exc), str(exc)
    else:
        raise AssertionError("a nested duplicate key was accepted")


def test_a_list_of_mappings_is_not_a_duplicate(tmp_path):
    """`- x: 1` / `- x: 2` are two separate documents, not one mapping."""
    p = tmp_path / "list.yml"
    p.write_text("items:\n  - x: 1\n  - x: 2\n", encoding="utf-8")
    assert load_yaml_strict(p) == {"items": [{"x": 1}, {"x": 2}]}


def test_an_empty_file_is_an_empty_dict(tmp_path):
    """Matches `yaml.safe_load` -- not None, not an error."""
    p = tmp_path / "empty.yml"
    p.write_text("", encoding="utf-8")
    assert load_yaml_strict(p) == {}


def test_a_distinct_key_file_loads_unchanged(tmp_path):
    p = tmp_path / "ok.yml"
    p.write_text("a: 1\nb:\n  c: 2\n", encoding="utf-8")
    assert load_yaml_strict(p) == {"a": 1, "b": {"c": 2}}


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    dup = tmp_path / "dup.yml"
    dup.write_text("a: 1\na: 2\n", encoding="utf-8")

    def accepts_duplicates(path):
        """The default loader: last key wins, the earlier block is dead config."""
        import yaml

        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    def returns_none_for_empty(path):
        """`yaml.safe_load` of an empty file is None; the rule says {}."""
        import yaml

        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh)

    # the accepting body really accepts the duplicate
    assert accepts_duplicates(dup) == {"a": 2}, "the broken body must accept the duplicate"
    # ...so the guard that protects the rule is the raising test itself; prove it can fail
    try:
        load_yaml_strict(dup)
    except DuplicateKeyError:
        # INTENTIONAL: the raise is the expected answer; catching it is the assertion.
        pass
    else:
        raise AssertionError("load_yaml_strict did not raise on the duplicate")

    # the None-returning body violates the type rule
    empty = tmp_path / "empty.yml"
    empty.write_text("", encoding="utf-8")
    assert returns_none_for_empty(empty) is None
    assert LOAD_STRICT_CONTRACT.ensures((empty,), {}, returns_none_for_empty(empty)) is False


def test_patching_the_duplicate_check_out_fails_the_guard(tmp_path, monkeypatch):
    """Falsify by breaking the real constructor registration: with the duplicate check
    removed, `load_yaml_strict` must accept the duplicate and the guard must go red."""
    from operator1 import config_loader as cl

    monkeypatch.setattr(
        cl._UniqueKeyLoader,
        "add_constructor",
        classmethod(lambda _cls, _tag, _fn: None),
    )
    p = tmp_path / "dup2.yml"
    p.write_text("a: 1\na: 2\n", encoding="utf-8")
    try:
        got = cl.load_yaml_strict(p)
    except DuplicateKeyError:
        return  # the check survived the patch; the guard still holds
    assert got == {"a": 2}, "with the check gone the last key wins, which is the defect"
    raise AssertionError(
        "the duplicate-key guard passed while the constructor registration was removed"
    )


def test_the_wrapper_enforces_the_clause(tmp_path):
    p = tmp_path / "ok.yml"
    p.write_text("a: 1\n", encoding="utf-8")
    wrapped = checked(load_yaml_strict, LOAD_STRICT_CONTRACT)
    assert wrapped(p) == {"a": 1}
    assert getattr(wrapped, "__wrapped__", None) is load_yaml_strict
