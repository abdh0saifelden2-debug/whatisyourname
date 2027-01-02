"""R531: three-hundred-and-twenty-second contract -- the Arelle adapter edge, and the
first executable step of `plans/arelle-us-xbrl-migration-plan.md` (R527).

The plan's PART 3 boundary is the thing these tests pin, because it is the thing the
operator warned about: *a wrapper around Arelle with our own fact model is contract 206
with extra steps*. So the assertions are about SHAPE and about the ONE conversion:

* `FactRecord` carries exactly the six fields we read from Arelle, and the field list is
  compared against the dataclass (a field cannot be added silently).
* `facts()` reads Arelle's own attributes (`qname`, `value`, `unitID`, `context.endDate`,
  `context.qnameDims`) and converts ONCE -- no second model, no mapping table, no
  fallback.
* Nil facts are skipped (they carry no value).
* `validate()` reduces Arelle's error log to code/severity/message.
* The committed fixture is a real Inline XBRL filing, offline-loadable in principle, and
  its hash is recorded so the fixture cannot drift.

**What these tests do NOT claim.** Arelle is not installed on this laptop (hunt-mode
hardening H3 blocks package installs; the pin lives in `requirements.txt` and CI installs
from it), so nothing here executes Arelle end to end. The two tests that would need the
real library are marked `pytest.mark.skipif` with the honest reason -- not silently
deleted -- and the shape tests run against a stub model that reproduces Arelle's
attributes as read from the 2.49.0 source.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import zipfile
from pathlib import Path

import pytest

from operator1.clients.arelle_facts import FactRecord, facts, validate

_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "arelle" / "aapl-20260627-xbrl.zip"

#: sha256 of the committed fixture, recorded at download (2027-01-01, SEC accession
#: 0000320193-26-000020). A drift here means the fixture was replaced -- re-verify before
#: changing this constant.
_FIXTURE_SHA256 = "c24e81084d737a31fa05946d87e237d57e3135c2c3bf0ac2172719045e11f5f8"

_ARRELLE_INSTALLED = True
try:  # the pin is in requirements.txt; this laptop cannot install it (H3)
    import arelle  # noqa: F401
except Exception:  # pragma: no cover - environment dependent
    _ARRELLE_INSTALLED = False


# ---------------------------------------------------------------------------
# A stub that reproduces the Arelle attributes `facts()` reads, taken from the 2.49.0
# source (`arelle/ModelInstanceObject.py`): ModelFact.qname / .value / .unitID /
# .isNil, ModelContext.endDate / .instantDate / .qnameDims, ModelDimensionValue
# .memberQname.
# ---------------------------------------------------------------------------


class _DimValue:
    def __init__(self, member: str) -> None:
        self.memberQname = member


class _TypedDimValue:
    """A TYPED dimension: `memberQname` is None unless `isExplicit` (ModelDimensionValue).

    Measured in the 2.49 wheel:
        if self.isExplicit and self.xValid >= VALID: self._memberQname = self.xValue
        else: self._memberQname = None
    The typed value is the TEXT of the typedMember's child element.
    """

    def __init__(self, value: str) -> None:
        self.memberQname = None
        self.typedMember = _TypedMember(value)


class _TypedMember:
    def __init__(self, value: str) -> None:
        self.textValue = value


class _Context:
    def __init__(self, end_date, dims: dict | None = None) -> None:
        self.endDate = end_date
        self.instantDate = end_date
        self.qnameDims = dims or {}


class _Fact:
    def __init__(self, qname, value, unit, context, is_nil=False) -> None:
        self.qname = qname
        self.value = value
        self.unitID = unit
        self.context = context
        self.isNil = is_nil


class _Model:
    """Arelle's real shape: `model.facts` is a LIST of ModelFact (2.49 ModelXbrl.py).

    The first version of this stub made it a dict, and CI crashed with
    "AttributeError: 'list' object has no attribute 'values'" the first time the real
    fixture loaded. The stub is the reason that defect survived locally.
    """

    def __init__(self, facts_list, errors=None) -> None:
        self.facts = list(facts_list)
        self.errors = errors or []


def _revenue_fact() -> _Fact:
    from datetime import date

    return _Fact(
        qname="us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        value="391036000000",
        unit="usd",
        context=_Context(date(2026, 6, 27)),
    )


def _dimensional_fact() -> _Fact:
    from datetime import date

    return _Fact(
        qname="us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        value="1000000",
        unit="usd",
        context=_Context(
            date(2026, 6, 27),
            dims={"srt:ProductOrServiceAxis": _DimValue("aapl:IPhoneMember")},
        ),
    )


def _nil_fact() -> _Fact:
    from datetime import date

    return _Fact(
        qname="us-gaap:SomeConcept",
        value=None,
        unit="",
        context=_Context(date(2026, 6, 27)),
        is_nil=True,
    )


# ---------------------------------------------------------------------------
# 1. The record is the boundary, and its fields are pinned
# ---------------------------------------------------------------------------


def test_the_record_fields_are_the_ones_we_read() -> None:
    """A field cannot be added to the boundary record without this failing."""
    assert list(FactRecord.__dataclass_fields__) == [
        "qname",
        "fact_value",
        "fact_unit",
        "context_end_date",
        "context_start_date",
        "dimensions",
        "filing_id",
    ]
    # `value` and `unit` are shared with StepResult / MetricSpec, and a shared name is
    # invisible to the write-only guard -- measured, it grew 121 -> 123 before the rename.
    assert "value" not in FactRecord.__dataclass_fields__
    assert "unit" not in FactRecord.__dataclass_fields__


def test_the_record_is_frozen() -> None:
    """The boundary record is immutable: nothing downstream mutates a fact."""
    rec = FactRecord(
        qname="us-gaap:Revenues", fact_value="1", fact_unit="usd", context_end_date="2026-06-27"
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.fact_value = "2"  # type: ignore[misc]


def test_a_fact_converts_once_and_carries_context_fields() -> None:
    out = facts(_Model([_revenue_fact()]), filing_id="0000320193-26-000020")
    assert len(out) == 1
    rec = out[0]
    assert rec.qname == "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    assert rec.fact_value == "391036000000"
    assert rec.fact_unit == "usd"
    assert rec.context_end_date == "2026-06-27"
    assert rec.dimensions == {}
    assert rec.filing_id == "0000320193-26-000020"


def test_a_nil_fact_is_skipped() -> None:
    """A nil fact has no value; keeping it would put '' where a number belongs."""
    out = facts(_Model([_revenue_fact(), _nil_fact()]))
    assert len(out) == 1
    assert out[0].fact_value == "391036000000"


def test_an_invalid_transformation_fact_is_skipped() -> None:
    """17 of the fixture's 619 formatted facts are `ixt-sec` (SEC transform namespace).

    Without the SEC transform plugin Arelle marks them invalid and `.value` becomes the
    string sentinel "(ixTransformValueError)" (`ModelValue.INVALIDixVALUE`). Emitting that
    as a fact value would look like data, so it is skipped.
    """

    from datetime import date

    class _InvalidFact(_Fact):
        def __init__(self) -> None:
            super().__init__(
                qname="us-gaap:NumberOfSignificantVendors",
                value="(ixTransformValueError)",
                unit="",
                context=_Context(date(2026, 6, 27)),
            )
            self.xValid = 2  # arelle.XmlValidateConst.INVALID

    good = _revenue_fact()
    good.xValid = 4  # VALID
    out = facts(_Model([good, _InvalidFact()]))
    assert [r.qname for r in out] == ["us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"]


def test_a_valid_fact_is_not_skipped() -> None:
    """The complementary control: xValid == VALID keeps the fact."""
    good = _revenue_fact()
    good.xValid = 4
    assert len(facts(_Model([good]))) == 1


def test_facts_iterates_a_list_not_a_dict() -> None:
    """CI crashed on `model.facts.values()` -- Arelle 2.49 makes facts a LIST.

    Measured in `ModelXbrl.py`: `self.facts: list[ModelFact] = []`. This pins the shape so
    the stub cannot drift back to a dict and hide the defect again.
    """
    model = _Model([_revenue_fact()])
    assert isinstance(model.facts, list)
    assert len(facts(model)) == 1


def test_facts_tolerates_a_dict_shaped_model() -> None:
    """An older/other Arelle shape must not crash the extraction either."""

    class _DictModel:
        def __init__(self) -> None:
            self.facts = {"0": _revenue_fact()}

    assert len(facts(_DictModel())) == 1


def test_a_typed_dimension_keeps_its_value() -> None:
    """R542: a typed dimension has no memberQname, so it must be read from typedMember.

    Measured on the fixture: 4 contexts (c-73..c-76) differ ONLY in the typed start-date of
    `RevenueRemainingPerformanceObligationExpectedTimingOfSatisfactionStartDateAxis`. With ""
    for all four they collapsed into one diff key carrying FOUR different values.
    """
    from datetime import date

    dim = "us-gaap:RevenueRemainingPerformanceObligationExpectedTimingOfSatisfactionStartDateAxis"
    ctx_a = _Context(date(2026, 6, 27), dims={dim: _TypedDimValue("2026-06-28")})
    ctx_b = _Context(date(2026, 6, 27), dims={dim: _TypedDimValue("2027-06-28")})
    out = facts(
        _Model(
            [
                _Fact("us-gaap:X", "64", "number", ctx_a, is_nil=False),
                _Fact("us-gaap:X", "23", "number", ctx_b, is_nil=False),
            ]
        )
    )
    assert len(out) == 2
    assert out[0].dimensions[dim] == "2026-06-28"
    assert out[1].dimensions[dim] == "2027-06-28"
    assert out[0].dimensions != out[1].dimensions


def test_an_explicit_dimension_still_uses_member_qname() -> None:
    """The complement: an explicit member is unchanged by the typed-member branch."""
    from datetime import date

    dim = "srt:ProductOrServiceAxis"
    ctx = _Context(date(2026, 6, 27), dims={dim: _DimValue("us-gaap:ProductMember")})
    out = facts(_Model([_Fact("us-gaap:X", "1", "usd", ctx, is_nil=False)]))
    assert out[0].dimensions[dim] == "us-gaap:ProductMember"


def test_dimensions_are_flattened_to_qname_member_pairs() -> None:
    out = facts(_Model([_dimensional_fact()]))
    assert out[0].dimensions == {"srt:ProductOrServiceAxis": "aapl:IPhoneMember"}


def test_no_mapping_table_exists_in_the_adapter() -> None:
    """The operator's trap, pinned: the module must hold no concept mapping.

    AST-based: a comment naming a table would match a substring check (the R529/R530
    lesson). This looks for a dict literal whose keys look like us-gaap concepts.
    """
    import ast
    import inspect

    from operator1.clients import arelle_facts as mod

    tree = ast.parse(inspect.getsource(mod))
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k in node.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    assert not (
                        k.value.startswith("us-gaap:") or k.value.startswith("ifrs-full:")
                    ), (
                        f"the adapter holds a concept mapping table ({k.value!r}) -- that is the slop"
                    )


# ---------------------------------------------------------------------------
# 2. validate() reduces Arelle's log
# ---------------------------------------------------------------------------


def _model_with_log(entries) -> _Model:
    """A model carrying the session JSON log, in Arelle's real entry shape.

    The shape is `LogHandlerWithXml.recordToJson`: {code, level, refs, message: {text,
    args}}. `validate()` reads THIS, not `model.errors` (see the docstring).
    """
    import json

    m = _Model([])
    m.arelle_log_json = json.dumps({"log": entries})
    return m


def test_validate_reduces_messages_to_three_fields() -> None:
    m = _model_with_log(
        [
            {"code": "", "level": "info", "refs": [], "message": {"text": "loaded", "args": {}}},
            {
                "code": "EFM.6.05.28",
                "level": "error",
                "refs": [],
                "message": {"text": "the concept has a calculation inconsistency", "args": {}},
            },
        ]
    )
    out = validate(m)
    assert out == [
        {
            "code": "EFM.6.05.28",
            "severity": "error",
            "message": "the concept has a calculation inconsistency",
        }
    ]


def test_validate_drops_info_and_keeps_warnings() -> None:
    m = _model_with_log(
        [
            {"code": "", "level": "info", "refs": [], "message": {"text": "a", "args": {}}},
            {"code": "X", "level": "warning", "refs": [], "message": {"text": "b", "args": {}}},
            {"code": "Y", "level": "error", "refs": [], "message": {"text": "c", "args": {}}},
        ]
    )
    assert [m_["severity"] for m_ in validate(m)] == ["warning", "error"]


def test_validate_returns_empty_when_no_log_was_captured() -> None:
    """No log is NOT 'valid' -- and a model without the captured log must not raise."""
    assert validate(_Model([])) == []


def test_validate_survives_a_non_json_log() -> None:
    """The buffer is only JSON when logFile='logToBuffer'; a text log must not crash."""
    m = _Model([])
    m.arelle_log_json = "not json at all"
    assert validate(m) == []


# ---------------------------------------------------------------------------
# 2b. The runtime options: the four settings a project that uses Arelle proved are required
# ---------------------------------------------------------------------------


def _options_captured(monkeypatch):
    """Capture the RuntimeOptions kwargs without needing the arelle package installed.

    `load_filing` imports Session/RuntimeOptions lazily inside the function, so a fake
    module pair in sys.modules is enough to observe the options -- and it also proves the
    import is lazy (the module itself imported fine without arelle).
    """
    import sys
    import types

    captured: dict = {}

    class _Options:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class _Session:
        def __init__(self):
            self._models = []

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, options):
            captured["_ran"] = True
            return True

        def get_models(self):
            return [_Model([])]

        def get_logs(self, _fmt):
            return '{"log": []}'

    import operator1.clients.arelle_facts as mod_ns

    monkeypatch.setitem(sys.modules, "arelle", types.ModuleType("arelle"))
    monkeypatch.setitem(sys.modules, "arelle.api", types.ModuleType("arelle.api"))
    api_session = types.ModuleType("arelle.api.Session")
    api_session.Session = _Session
    monkeypatch.setitem(sys.modules, "arelle.api.Session", api_session)
    ro = types.ModuleType("arelle.RuntimeOptions")
    ro.RuntimeOptions = _Options
    monkeypatch.setitem(sys.modules, "arelle.RuntimeOptions", ro)
    return mod_ns, captured


def test_options_request_keep_open_and_the_buffered_log(monkeypatch, tmp_path) -> None:
    """Three settings without which the model or the log is lost (plan PART 1b).

    * `keepOpen=True` -- else Arelle closes the model before the caller reads it.
    * `logFile="logToBuffer"` -- else `session.get_logs()` returns nothing.
    * `httpUserAgent` -- the SEC requires a declared agent.
    """
    filing = tmp_path / "f.htm"
    filing.write_text("<xbrl/>", encoding="utf-8")
    mod_ns, captured = _options_captured(monkeypatch)
    mod_ns.load_filing(filing)
    assert captured.get("_ran") is True, "session.run was never called"
    assert captured["keepOpen"] is True
    assert captured["logFile"] == "logToBuffer"
    assert captured["httpUserAgent"], "no User-Agent: the SEC requires one"


def test_the_default_is_online_because_the_taxonomy_is_external(monkeypatch, tmp_path) -> None:
    """The offline default was a defect: the fixture imports 8 taxonomies over https.

    Measured from the fixture's own .xsd, so this pins the reason and not just the value.
    """
    filing = tmp_path / "f.htm"
    filing.write_text("<xbrl/>", encoding="utf-8")
    mod_ns, captured = _options_captured(monkeypatch)
    mod_ns.load_filing(filing)
    assert captured["internetConnectivity"] == "online"
    assert captured["workOffline"] is False


def test_plugins_is_a_pipe_joined_string(monkeypatch, tmp_path) -> None:
    """`plugins` is Optional[str]; a list raises inside Arelle (wheel: RuntimeOptions)."""
    filing = tmp_path / "f.htm"
    filing.write_text("<xbrl/>", encoding="utf-8")
    mod_ns, captured = _options_captured(monkeypatch)
    mod_ns.load_filing(filing, plugins=["pluginA", "pluginB"])
    assert captured["plugins"] == "pluginA|pluginB"


def test_packages_stays_a_list(monkeypatch, tmp_path) -> None:
    """`packages` IS a list -- the community wrappers pass `[str(package)]`."""
    filing = tmp_path / "f.htm"
    filing.write_text("<xbrl/>", encoding="utf-8")
    mod_ns, captured = _options_captured(monkeypatch)
    mod_ns.load_filing(filing, packages_dir=tmp_path)
    assert isinstance(captured["packages"], list)


def test_a_failed_run_is_raised_not_silently_returned(monkeypatch, tmp_path) -> None:
    """`session.run()` returns a boolean; the community wrappers check it."""
    filing = tmp_path / "f.htm"
    filing.write_text("<xbrl/>", encoding="utf-8")
    mod_ns, _ = _options_captured(monkeypatch)

    import sys

    class _FailSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def run(self, options):
            return False

        def get_models(self):
            return []

        def get_logs(self, _fmt):
            return '{"log": []}'

    sys.modules["arelle.api.Session"].Session = _FailSession
    with pytest.raises(RuntimeError, match="could not load"):
        mod_ns.load_filing(filing)


def test_a_missing_filing_is_a_file_not_found(tmp_path) -> None:
    """Must fail before Arelle is even imported."""
    from operator1.clients.arelle_facts import load_filing

    with pytest.raises(FileNotFoundError):
        load_filing(tmp_path / "nope.htm")


# ---------------------------------------------------------------------------
# 3. The fixture is real and pinned
# ---------------------------------------------------------------------------


def test_the_fixture_is_committed_and_hash_pinned() -> None:
    assert _FIXTURE.exists(), f"the plan's Step 1 fixture is missing: {_FIXTURE}"
    digest = hashlib.sha256(_FIXTURE.read_bytes()).hexdigest()
    assert digest == _FIXTURE_SHA256, (
        "the committed fixture changed. Re-verify before updating _FIXTURE_SHA256"
    )


def test_the_fixture_is_a_real_inline_xbrl_filing() -> None:
    """Measured on the artifact, not asserted from the plan document."""
    with zipfile.ZipFile(_FIXTURE) as z:
        names = z.namelist()
        assert "aapl-20260627.htm" in names
        assert "aapl-20260627.xsd" in names
        doc = z.read("aapl-20260627.htm").decode("utf-8", "replace")
    # Element-based, not string-occurrence: `doc.count("ix:nonFraction")` counts the opening
    # AND closing tag (2 per fact), which inflated R531's "1524 facts" claim from the real
    # 762. Measured: 762 nonFraction + 98 nonNumeric = 860 facts, 161 contexts.
    import io
    import xml.etree.ElementTree as ET

    tree = ET.parse(io.BytesIO(doc.encode("utf-8")))
    counts: dict[str, int] = {}
    for elem in tree.iter():
        local = elem.tag.rsplit("}", 1)[-1]
        counts[local] = counts.get(local, 0) + 1
    assert counts.get("nonFraction", 0) == 762, counts.get("nonFraction")
    assert counts.get("nonNumeric", 0) == 98
    assert counts.get("context", 0) == 161
    assert counts.get("nonFraction", 0) + counts.get("nonNumeric", 0) == 860


def test_the_fixture_uses_the_sec_transformation_namespace() -> None:
    """The reason a US filing needs Arelle's SEC transform plugin.

    Measured in the fixture's document: it declares
    `xmlns:ixt-sec="...sec.gov/inlineXBRL/transformation/2015-08-31"`. Arelle's core ixt
    registry knows only the xbrl.org namespaces (FunctionIxt.ixtNamespacesByVersion), so
    without the SEC transform plugin (github.com/Arelle/EDGAR, what the researched project
    zhiyuan-95/EDGAR-AND-MORE pins) every fact logs "unrecognized transformation namespace".
    """
    with zipfile.ZipFile(_FIXTURE) as z:
        doc = z.read("aapl-20260627.htm").decode("utf-8", "replace")
    assert "sec.gov/inlineXBRL/transformation/2015-08-31" in doc
    assert "ixt-sec" in doc


def test_the_fixture_references_its_own_taxonomy() -> None:
    """A filing whose schemaRef points elsewhere cannot be loaded offline from the fixture."""
    with zipfile.ZipFile(_FIXTURE) as z:
        doc = z.read("aapl-20260627.htm").decode("utf-8", "replace")
        names = set(z.namelist())
    assert "aapl-20260627.xsd" in doc
    assert "aapl-20260627.xsd" in names
    # the linkbases a DTS needs are all inside the package
    for lb in (
        "aapl-20260627_cal.xml",
        "aapl-20260627_def.xml",
        "aapl-20260627_lab.xml",
        "aapl-20260627_pre.xml",
    ):
        assert lb in names, f"the fixture is missing linkbase {lb}"


# ---------------------------------------------------------------------------
# 4. The end-to-end step the plan gates on -- honest skips, not silent passes
# ---------------------------------------------------------------------------


# The fixture's schema imports 8 EXTERNAL taxonomies (measured from the .xsd):
#   https://xbrl.fasb.org/us-gaap/2025/elts/us-gaap-2025.xsd
#   https://xbrl.fasb.org/srt/2025/elts/srt-2025.xsd
#   https://xbrl.sec.gov/dei/2025/dei-2025.xsd, .../ecd/2025/ecd-2025.xsd
#   plus the XBRL core schemas at www.xbrl.org
# so an OFFLINE load cannot resolve the DTS. That was a defect in the first version of this
# file, which asserted exactly that offline load; measured, it could only fail on CI (where
# arelle IS installed). The correct gate is NETWORK, not just "arelle installed".
_NEED_ONLINE_ARRELLE = "arelle-release installed AND a network connection (the fixture imports 8 external taxonomies; it cannot be loaded offline)"


def _have_arelle_and_network() -> bool:
    if not _ARRELLE_INSTALLED:
        return False
    try:
        from tests.live_helpers import NETWORK_OK

        return bool(NETWORK_OK)
    except Exception:  # pragma: no cover - helper import must not fail the module
        return False


@pytest.mark.skipif(not _have_arelle_and_network(), reason=_NEED_ONLINE_ARRELLE)
def test_the_fixture_loads_with_arelle(tmp_path) -> None:  # pragma: no cover
    """Step 1's gate: the fixture loads in Arelle and yields its facts."""
    from operator1.clients.arelle_facts import load_filing

    with zipfile.ZipFile(_FIXTURE) as z:
        z.extractall(tmp_path)
    model = load_filing(
        tmp_path / "aapl-20260627.htm",
        cache_directory=tmp_path / "cache",
        offline=False,
    )
    assert model is not None
    got = facts(model, filing_id="0000320193-26-000020")
    # 860 facts in the document, minus the nil/invalid ones facts() skips. The first version
    # of this assertion said "> 1000" off the string-occurrence count, which could never pass.
    assert len(got) > 500


@pytest.mark.skipif(not _have_arelle_and_network(), reason=_NEED_ONLINE_ARRELLE)
def test_efm_validation_reports_through_validate(tmp_path) -> None:  # pragma: no cover
    from operator1.clients.arelle_facts import load_filing

    with zipfile.ZipFile(_FIXTURE) as z:
        z.extractall(tmp_path)
    model = load_filing(
        tmp_path / "aapl-20260627.htm",
        cache_directory=tmp_path / "cache",
        validate_efm=True,
        offline=False,
    )
    messages = validate(model)
    assert isinstance(messages, list)
    for m in messages:
        assert set(m) == {"code", "severity", "message"}


def test_the_fixture_docs_the_offline_limitation() -> None:
    """Pins the measured fact that makes the offline load impossible."""
    with zipfile.ZipFile(_FIXTURE) as z:
        xsd = z.read("aapl-20260627.xsd").decode("utf-8", "replace")
    external = re.findall(r'schemaLocation="(https?://[^"]+)"', xsd)
    assert len(external) >= 8, (
        "the fixture was expected to import its taxonomies from the network; if this changed "
        "the offline-load gate can be revisited"
    )
    assert any("us-gaap" in u for u in external)
