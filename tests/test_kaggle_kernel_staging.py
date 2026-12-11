"""The Kaggle kernel's staging step must handle how Kaggle really stores datasets.

Measured facts (see ``plans/kaggle-platform-model.md``):

1. A dataset uploaded with ``dir_mode="zip"`` is stored **extracted**. The mount
   root is the repo itself (``main.py``, ``tests/``, ``operator1/``, ``config/``),
   not an archive. Verified with ``kaggle datasets files abduk5/operator1-tests``:
   the listing is repo paths, and there is no zip.
2. The mount prefix is not guaranteed to be ``/kaggle/input/<slug>``. A real prior
   kernel on this account logged its dataset under
   ``/kaggle/input/datasets/<owner>/<slug>`` — an extra ``datasets/`` level.
3. That prior kernel ERRORed in ~7 seconds because it assumed one layout, found
   nothing, and exited.

The generated kernel is a string, so this test executes its pure functions against
a fake mount built to match the measured layout. It is the only way to test the
remote step without waiting in Kaggle's queue.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from operator1.monitoring.kaggle_tests import _test_kernel_script


def _kernel_namespace(tmp_path: Path, *, input_root: Path, work: Path) -> dict:
    """Execute the generated kernel script's functions in a controlled namespace."""
    src = _test_kernel_script(["-q", "tests/"])
    body = src.split("if __name__")[0]
    ns: dict = {}
    exec(compile(body, "kernel.py", "exec"), ns)
    ns["INPUT_ROOT"] = input_root
    ns["WORK"] = work
    return ns


def _make_repo(root: Path) -> Path:
    """A minimal tree matching what the test bundle contains."""
    (root / "operator1" / "monitoring").mkdir(parents=True)
    (root / "tests").mkdir(parents=True)
    (root / "config").mkdir(parents=True)
    (root / "main.py").write_text("# entry\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (root / "operator1" / "monitoring" / "mod.py").write_text("# m\n", encoding="utf-8")
    (root / "tests" / "test_a.py").write_text("def test_a(): pass\n", encoding="utf-8")
    return root


# ---------------------------------------------------------------------------
# The real layout


def test_finds_the_repo_under_the_datasets_prefix(tmp_path):
    """`/kaggle/input/datasets/<owner>/<slug>` — the extra level a prior kernel missed."""
    input_root = tmp_path / "input"
    repo = _make_repo(input_root / "datasets" / "abduk5" / "operator1-tests")

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    assert ns["find_repo_dir"](input_root) == repo


def test_finds_the_repo_directly_under_input(tmp_path):
    """The other layout Kaggle has used: `/kaggle/input/<slug>`."""
    input_root = tmp_path / "input"
    repo = _make_repo(input_root / "operator1-tests")

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    assert ns["find_repo_dir"](input_root) == repo


def test_stages_an_extracted_dataset_and_reports_success(tmp_path):
    input_root = tmp_path / "input"
    _make_repo(input_root / "datasets" / "abduk5" / "operator1-tests")
    work = tmp_path / "work"

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=work)
    assert ns["find_and_stage"]() == 0

    assert (work / "main.py").is_file()
    assert (work / "tests").is_dir()
    assert (work / "operator1").is_dir()
    assert (work / "tests" / "test_a.py").is_file()


def test_the_copy_does_not_mutate_the_mount(tmp_path):
    """The mount is read-only in reality; staging must copy, not run in place."""
    input_root = tmp_path / "input"
    repo = _make_repo(input_root / "datasets" / "abduk5" / "operator1-tests")
    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")

    ns["find_and_stage"]()
    assert not (repo / "__pycache__").exists()
    assert not (repo / ".pytest_cache").exists()


# ---------------------------------------------------------------------------
# Failure modes report a code, never a silent success


def test_missing_mount_fails_loudly(tmp_path):
    input_root = tmp_path / "input"
    input_root.mkdir()  # empty: nothing mounted
    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    assert ns["find_and_stage"]() == 2


def test_a_repo_without_tests_is_not_success(tmp_path):
    """A repo with main.py but no tests/ must not read as success.

    ``find_repo_dir`` requires both `main.py` and `tests/` (a directory with only
    one of them is not the bundle we want), so such a mount is not found at all
    and staging fails with 2. The important property is the one asserted: a
    missing tests/ can never yield rc 0, because a zero would let pytest collect
    nothing and report a vacuous pass.
    """
    input_root = tmp_path / "input"
    root = input_root / "operator1-tests"
    (root / "operator1").mkdir(parents=True)
    (root / "main.py").write_text("# entry\n", encoding="utf-8")
    # deliberately no tests/

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    rc = ns["find_and_stage"]()
    assert rc != 0, "a bundle with no tests/ must never report success"
    assert rc == 2


def test_a_repo_with_tests_but_no_main_fails(tmp_path):
    input_root = tmp_path / "input"
    root = input_root / "operator1-tests"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_a.py").write_text("def test_a(): pass\n", encoding="utf-8")

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    # find_repo_dir requires main.py, so nothing is found at all.
    assert ns["find_and_stage"]() == 2


# ---------------------------------------------------------------------------
# The zip fallback still works (older bundles / other callers)


def test_stages_from_a_zip_when_no_directory_exists(tmp_path):
    import zipfile

    input_root = tmp_path / "input"
    input_root.mkdir()
    src_repo = _make_repo(tmp_path / "src")
    with zipfile.ZipFile(input_root / "bundle.zip", "w") as z:
        for p in src_repo.rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(src_repo))

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    assert ns["find_and_stage"]() == 0
    assert (tmp_path / "work" / "tests").is_dir()


def test_stages_from_a_zip_that_nests_the_repo(tmp_path):
    import zipfile

    input_root = tmp_path / "input"
    input_root.mkdir()
    src_repo = _make_repo(tmp_path / "src")
    # Nest everything under a single top-level folder inside the archive.
    with zipfile.ZipFile(input_root / "bundle.zip", "w") as z:
        for p in src_repo.rglob("*"):
            if p.is_file():
                z.write(p, Path("operator1-tests") / p.relative_to(src_repo))

    ns = _kernel_namespace(tmp_path, input_root=input_root, work=tmp_path / "work")
    assert ns["find_and_stage"]() == 0
    assert (tmp_path / "work" / "main.py").is_file()


def test_the_kernel_script_compiles():
    compile(_test_kernel_script(["-q", "tests/"]), "kernel.py", "exec")


@pytest.mark.parametrize("args", [["-q", "tests/"], ["tests/test_x.py", "-k", "name"], []])
def test_the_kernel_script_compiles_for_any_pytest_args(args):
    compile(_test_kernel_script(args), "kernel.py", "exec")
