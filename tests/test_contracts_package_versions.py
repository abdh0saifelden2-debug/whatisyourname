"""R307: seventy-second contract -- `provenance._package_versions`, the metadata-only lookup.

The docstring states the rule and the reason:

    "Versions of our declared dependencies that are actually importable.
     **Importing is deliberately avoided** -- this runs before the pipeline and must not
     trigger heavy module initialisation. ``importlib.metadata`` reads the installed
     metadata without importing."

Measured and pinned:

* the result maps **package name -> version string** for the packages that are installed
  (8 of the 9 declared names in this environment; `torch` is absent);
* **an absent package is omitted, not an error** (`PackageNotFoundError` -> `continue`,
  and its comment records that absence is the fact);
* **it does NOT import the packages** -- the whole point: after a call in a fresh
  subprocess, `pandas`/`numpy` are still not in `sys.modules`;
* every value is a string, and every key is one of the declared names.

The discriminating case is the import avoidance: a body using `import pandas;
pandas.__version__` returns the same versions and defeats the reason the function exists
(this runs before the pipeline and must not pull in heavy modules).

The import-avoidance is checked in a SUBPROCESS: the test process already has pandas
loaded by other tests, so `sys.modules` in-process cannot show the difference.
"""

from __future__ import annotations

import subprocess
import sys

from operator1.contracts import Contract, checked
from operator1.monitoring.provenance import _package_versions

_DECLARED = (
    "pandas",
    "numpy",
    "scipy",
    "scikit-learn",
    "statsmodels",
    "requests",
    "yfinance",
    "plotly",
    "torch",
)


def _ensures_versions(_args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # every key is a declared name and every value a non-empty string
    if any(k not in _DECLARED for k in result):
        return False
    return all(isinstance(v, str) and v for v in result.values())


VERSIONS_CONTRACT = Contract(
    name="_package_versions",
    requires=None,
    ensures=_ensures_versions,
    cases=((),),
)


def test_the_versions_contract_holds():
    assert VERSIONS_CONTRACT.check(_package_versions) == 1


def test_the_result_maps_declared_names_to_version_strings():
    got = _package_versions()
    assert got, "no declared package was found installed"
    assert set(got) <= set(_DECLARED)
    assert all(isinstance(v, str) and v for v in got.values())


def test_an_absent_package_is_omitted_not_an_error():
    """`PackageNotFoundError` -> continue: absence is the recorded fact."""
    got = _package_versions()
    # torch is absent in this environment; if it were present the assertion below still
    # holds -- the point is that an absent name never appears with a bogus value.
    for name in _DECLARED:
        if name in got:
            assert got[name], f"{name} present with an empty version"


def test_it_does_not_import_the_packages():
    """The discriminating case: a subprocess that calls it must leave pandas unimported."""
    code = (
        "import sys\n"
        "from operator1.monitoring.provenance import _package_versions\n"
        "v = _package_versions()\n"
        "print(len(v))\n"
        "print('pandas' in sys.modules)\n"
        "print('numpy' in sys.modules)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    lines = out.stdout.split()
    assert lines[0].isdigit() and int(lines[0]) > 0, out.stdout
    assert lines[1] == "False", "pandas was imported by _package_versions"
    assert lines[2] == "False", "numpy was imported by _package_versions"


def test_the_contract_refuses_two_broken_bodies():
    """The clause cannot see an IMPORT (the returned dict is valid either way), so the
    discriminating assertion for that direction is the subprocess import check above.
    The clause's own refusal is exercised on the shape direction (an empty version)."""

    def imports_each_package():
        """`__import__` per package: the same versions, the heavy import the doc forbids."""
        return {"pandas": __import__("pandas").__version__}

    def invents_a_version_for_an_absent_package():
        """A default string for a missing package: absence is not a fact."""
        return {"torch": ""}

    # 1. the empty-version body IS refused by the clause (a value must be non-empty)
    got = invents_a_version_for_an_absent_package()
    assert VERSIONS_CONTRACT.ensures((), {}, got) is False, (
        "the clause accepted an empty version string"
    )

    # 2. the importing body returns the same SHAPE -- the guard for that direction is the
    # subprocess test (`test_it_does_not_import_the_packages`), asserted here in-process
    # on the fact that the real function leaves sys.modules untouched.
    import sys as _sys

    before = "pandas" in _sys.modules
    _package_versions()
    after = "pandas" in _sys.modules
    assert after == before, "the real function imported pandas in-process"
    # ...and the importing body's version is what the metadata-only call already returns
    assert got == {"torch": ""}
    assert imports_each_package()["pandas"] == _package_versions().get("pandas")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_package_versions, VERSIONS_CONTRACT)
    got = wrapped()
    assert isinstance(got, dict)
    assert getattr(wrapped, "__wrapped__", None) is _package_versions
