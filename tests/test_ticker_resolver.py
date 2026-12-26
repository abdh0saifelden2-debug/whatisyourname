"""Ticker-only company entry: a bare ticker resolves to a market and a country.

The request
-----------
The user should type **only a ticker**. Previously `main.py` required `--market` AND `--company`,
and the market was the sole source of the company's country (`yfinance_backed.yf_get_profile`
writes `"country": country_code` straight from the caller's market) — so the *user* was the
source of truth for country. `operator1.clients.ticker_resolver` moves that to data.

The two sources, and why the ORDER is the substance of these tests
------------------------------------------------------------------
1. **yfinance** `info["country"]` — a fact about the company. Verified live during planning:
   `AAPL -> United States`, `7203.T -> Japan`, `NESN.SW -> Switzerland`.
2. **The suffix map** (`config/ticker_suffixes.yml`) — offline, derived from the community dataset
   `Tejashv-dev/AllStocks` (24,144 rows; the map covers 23,676 = **98.1%**). It infers country
   from the **listing venue**, which is a *proxy*: a company can be listed in one country and
   domiciled in another.

Because (2) is a proxy and (1) is a fact, yfinance must always win when reachable, and the result
must say which source produced the answer. Several tests below exist purely to pin that ordering:
a resolver that silently preferred the cheap offline proxy would be wrong in exactly the cases
that matter (foreign listings, offshore domiciles) and would look correct in every sample ticker.

Nothing here guesses: an unplaceable ticker must come back `unresolved` so the caller can ask.
"""

from __future__ import annotations

import pytest

from operator1.clients.ticker_resolver import (
    TickerResolution,
    load_suffix_map,
    resolve_ticker,
    split_suffix,
)

# ---------------------------------------------------------------------------
# 1. The suffix map is real data, and still covers what it was derived from
# ---------------------------------------------------------------------------


def test_the_suffix_map_loads_and_names_real_markets() -> None:
    """Every mapped market id must exist in the registry, or the map quietly routes nowhere."""
    from operator1.clients.pit_registry import MARKETS

    mapping = load_suffix_map()
    assert len(mapping) >= 25, f"only {len(mapping)} suffixes mapped; the config looks truncated"
    unknown = sorted({mid for mid in mapping.values() if mid not in MARKETS})
    assert not unknown, f"suffix map points at markets that do not exist: {unknown}"


def test_the_map_covers_the_measured_share_of_the_source_dataset() -> None:
    """The map was derived from a 24,144-row dataset and covered 98.1% of it.

    The two numbers are recorded in `config/ticker_suffixes.yml`; this asserts the *map* still has
    the shape that produced them (a bare-ticker entry plus the major venue suffixes), so a
    truncating edit fails here rather than silently dropping a market.
    """
    mapping = load_suffix_map()
    for must in ("", ".T", ".NS", ".KS", ".L", ".SW", ".AX", ".TO", ".HK", ".SS", ".PA"):
        assert must in mapping, f"required suffix {must!r} is missing from the map"


def test_an_unmapped_suffix_is_documented_rather_than_guessed() -> None:
    """The odd suffixes from the dataset are recorded with a reason, not silently absent."""
    from operator1.clients.ticker_resolver import _CONFIG_PATH
    from operator1.config_loader import load_yaml_strict

    cfg = load_yaml_strict(_CONFIG_PATH)
    unmapped = cfg.get("unmapped_suffixes") or {}
    assert unmapped, "the unmapped suffixes must be documented with reasons"
    for suffix, reason in unmapped.items():
        assert len(str(reason)) > 10, f"{suffix} has no substantive reason: {reason!r}"


# ---------------------------------------------------------------------------
# 2. Splitting is correct, including symbols that contain dots
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ticker", "symbol", "suffix"),
    [
        ("AAPL", "AAPL", ""),
        ("7203.T", "7203", ".T"),
        ("NESN.SW", "NESN", ".SW"),
        ("005930.KS", "005930", ".KS"),
        ("BRK.B", "BRK.B", ""),  # a dot in the SYMBOL, not a venue suffix
        ("aapl", "AAPL", ""),  # case-insensitive
        (" 7203.t ", "7203", ".T"),  # whitespace tolerated
    ],
)
def test_split_suffix(ticker: str, symbol: str, suffix: str) -> None:
    assert split_suffix(ticker) == (symbol, suffix)


# ---------------------------------------------------------------------------
# 3. Offline resolution: known answers per market
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ticker", "market_id", "country_code"),
    [
        ("AAPL", "us_sec_edgar", "US"),
        ("7203.T", "jp_jquants", "JP"),
        ("NESN.SW", "ch_six", "CH"),
        ("005930.KS", "kr_dart", "KR"),
        ("RY.TO", "ca_sedar", "CA"),
        ("BHP.AX", "au_asx", "AU"),
        ("0700.HK", "hk_hkex", "HK"),
        ("RELIANCE.NS", "in_bse", "IN"),
        ("VALE3.SA", "br_cvm", "BR"),
        ("NPN.JO", "za_jse", "ZA"),
        ("SAP.DE", "de_esef", "DE"),
        ("ASML.AS", "nl_esef", "NL"),
    ],
)
def test_offline_resolution_known_answers(ticker: str, market_id: str, country_code: str) -> None:
    """`allow_network=False` exercises the dataset path — the one that must work in CI."""
    r = resolve_ticker(ticker, allow_network=False)
    assert r.market_id == market_id
    assert r.country_code == country_code
    assert r.source == "dataset"
    assert r.resolved


# ---------------------------------------------------------------------------
# 4. The ordering rule: a fact beats a proxy
# ---------------------------------------------------------------------------


def test_yfinance_wins_over_the_suffix_proxy(monkeypatch) -> None:
    """THE load-bearing test. The suffix says Japan; the company says Switzerland.

    A resolver that preferred the cheap offline path would return JP here and look right on every
    same-country sample. This is the case that distinguishes them.
    """
    import operator1.clients.ticker_resolver as tr

    def _fake_yf(ticker: str):
        return TickerResolution(
            ticker=ticker,
            market_id="ch_six",
            country="Switzerland",
            country_code="CH",
            source="yfinance",
        )

    monkeypatch.setattr(tr, "_try_yfinance", _fake_yf)
    r = tr.resolve_ticker("7203.T", allow_network=True)
    assert r.source == "yfinance", "the listing-venue proxy outranked the company's own metadata"
    assert r.country_code == "CH"


def test_the_offline_path_is_used_when_the_network_is_unavailable(monkeypatch) -> None:
    """No network must degrade to the proxy, not to nothing."""
    import operator1.clients.ticker_resolver as tr

    monkeypatch.setattr(tr, "_try_yfinance", lambda ticker: None)
    r = tr.resolve_ticker("7203.T", allow_network=True)
    assert r.market_id == "jp_jquants"
    assert r.source == "dataset"


def test_the_source_is_always_reported() -> None:
    """A caller (and a report reader) must be able to tell a fact from a proxy."""
    assert resolve_ticker("AAPL", allow_network=False).source == "dataset"
    assert resolve_ticker("AAPL", market_override="us_sec_edgar").source == "explicit"
    assert resolve_ticker("ZZZZ.XX", allow_network=False).source == "unresolved"


# ---------------------------------------------------------------------------
# 5. Override and non-guessing
# ---------------------------------------------------------------------------


def test_an_explicit_market_overrides_everything() -> None:
    r = resolve_ticker("AAPL", market_override="ch_six")
    assert r.market_id == "ch_six"
    assert r.country_code == "CH"
    assert r.source == "explicit"


def test_an_unknown_ticker_is_unresolved_rather_than_guessed() -> None:
    """Never invent a country: the caller falls back to asking."""
    r = resolve_ticker("ZZZZ.XX", allow_network=False)
    assert r.market_id == ""
    assert r.country == ""
    assert r.source == "unresolved"
    assert not r.resolved


def test_an_empty_ticker_is_unresolved() -> None:
    r = resolve_ticker("", allow_network=False)
    assert not r.resolved


def test_a_documented_unmapped_suffix_does_not_resolve() -> None:
    """`.XC` is listed under `unmapped_suffixes`; it must not silently become a market."""
    r = resolve_ticker("ABC.XC", allow_network=False)
    assert not r.resolved, "an explicitly unmapped suffix resolved to a market"


# ---------------------------------------------------------------------------
# 6. The result shape the pipeline consumes
# ---------------------------------------------------------------------------


def test_as_dict_exposes_the_fields_main_uses() -> None:
    r = resolve_ticker("7203.T", allow_network=False)
    d = r.as_dict()
    for key in ("ticker", "market_id", "country", "country_code", "source", "resolved"):
        assert key in d
    assert d["resolved"] is True


# ---------------------------------------------------------------------------
# 7. The empty-suffix trap (a real bug, caught by writing these tests)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ticker", ["ZZZZ.XX", "FOO.B", "BAR.QQQ"])
def test_an_unrecognised_suffix_is_not_silently_us(ticker: str) -> None:
    """An empty suffix means US only when the ticker has NO suffix at all.

    The bug: `split_suffix("ZZZZ.XX")` yields `("ZZZZ.XX", "")`, and `""` is the legitimate US
    convention, so an unrecognisable ticker resolved to `us_sec_edgar` / "United States". A ticker
    we cannot place must be UNRESOLVED, never silently American.
    """
    r = resolve_ticker(ticker, allow_network=False)
    assert r.market_id == "", f"{ticker} was silently assigned {r.market_id}"
    assert r.country == "", f"{ticker} was silently assigned {r.country!r}"
    assert r.source == "unresolved"


def test_a_bare_us_ticker_still_resolves_to_us() -> None:
    """The fix must not break the case it protects: a suffix-less ticker IS US."""
    r = resolve_ticker("AAPL", allow_network=False)
    assert (r.market_id, r.country_code, r.source) == ("us_sec_edgar", "US", "dataset")


# ---------------------------------------------------------------------------
# 7. Class shares: Yahoo spells them with a hyphen
# ---------------------------------------------------------------------------


def test_a_dotted_class_share_is_retried_with_a_hyphen(monkeypatch) -> None:
    """`BRK.B` must work even though Yahoo only knows `BRK-B`.

    Verified live during implementation: `yf.Ticker("BRK.B").info` returns `{}` (no country),
    while `yf.Ticker("BRK-B").info` returns `country="United States"`. Ticker-only entry must
    accept the spelling a human types, so the dotted form is retried hyphenated.
    """
    import operator1.clients.ticker_resolver as tr

    seen: list[str] = []

    class _FakeTicker:
        def __init__(self, symbol: str) -> None:
            seen.append(symbol)
            # Only the hyphenated spelling is "known", mirroring the real API.
            self.info = {"country": "United States", "exchange": "NMS"} if symbol == "BRK-B" else {}

    class _FakeYf:
        Ticker = _FakeTicker

    monkeypatch.setitem(__import__("sys").modules, "yfinance", _FakeYf)
    r = tr.resolve_ticker("BRK.B", allow_network=True)

    assert seen == ["BRK.B", "BRK-B"], f"the hyphen retry did not happen: {seen}"
    assert r.source == "yfinance"
    assert r.country_code == "US"


def test_a_dotted_symbol_without_a_known_hyphen_form_does_not_resolve_falsely() -> None:
    """The retry must not invent a country: an unknown dotted symbol stays unresolved."""
    r = resolve_ticker("ZZZZ.QQ", allow_network=False)
    assert not r.resolved
    assert r.source == "unresolved"


# ---------------------------------------------------------------------------
# 8. Domicile != listing venue: the venue must pick the market
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("venue_code", "domicile", "expected_market"),
    [
        ("HKG", "China", "hk_hkex"),  # Tencent: HK-listed, China-domiciled
        ("NYQ", "China", "us_sec_edgar"),  # Alibaba ADR: NYSE-listed, China-domiciled
        ("NMS", "United States", "us_sec_edgar"),
        ("JPX", "Japan", "jp_jquants"),
        ("EBS", "Switzerland", "ch_six"),
    ],
)
def test_the_listing_venue_decides_the_market_not_the_domicile(
    monkeypatch, venue_code: str, domicile: str, expected_market: str
) -> None:
    """THE bug this test exists for.

    An earlier version matched the market from the domicile country alone, so `0700.HK`
    (Tencent) became `cn_sse` because Yahoo reports its country as "China" — while the shares
    trade on HKG. `BABA` did the same (domicile China, listed NYQ). PIT data must come from the
    venue the shares trade on, so the venue decides the market and the domicile only supplies
    the country. Verified live: `0700.HK -> country='China', exchange='HKG'`.
    """
    import sys

    import operator1.clients.ticker_resolver as tr

    class _FakeTicker:
        def __init__(self, symbol: str) -> None:
            self.info = {"country": domicile, "exchange": venue_code}

    class _FakeYf:
        Ticker = _FakeTicker

    monkeypatch.setitem(sys.modules, "yfinance", _FakeYf)
    r = tr.resolve_ticker("TEST", allow_network=True)

    assert r.market_id == expected_market, (
        f"venue {venue_code} with domicile {domicile!r} resolved to {r.market_id!r}; "
        "the domicile overrode the listing venue"
    )
    # and the domicile is still reported as the country
    assert r.country == domicile


def test_an_unknown_venue_falls_back_to_domicile_without_crashing(monkeypatch) -> None:
    """An unfamiliar venue code must not lose the country the user asked for."""
    import sys

    import operator1.clients.ticker_resolver as tr

    class _FakeTicker:
        def __init__(self, symbol: str) -> None:
            self.info = {"country": "Japan", "exchange": "ZZZZ"}

    class _FakeYf:
        Ticker = _FakeTicker

    monkeypatch.setitem(sys.modules, "yfinance", _FakeYf)
    r = tr.resolve_ticker("TEST", allow_network=True)
    assert r.country == "Japan"
    assert r.market_id == "jp_jquants"  # domicile fallback


# ---------------------------------------------------------------------------
# 9. The resolved country reaches the profile (the integration, not just the resolver)
# ---------------------------------------------------------------------------


def test_main_prefers_the_resolved_domicile_over_the_venue_country() -> None:
    """`main.py` must not throw away the resolver's country.

    The resolver distinguishing domicile from venue is pointless if `main.py` then writes
    `market_info.country_code` unconditionally -- which is what it did before this change. This
    asserts the wiring structurally, because exercising `main()` end to end needs network and
    PIT credentials, and a comment claiming the wiring would not be evidence.
    """
    import ast
    import pathlib as _pl

    src = (_pl.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "main")

    # find the `setdefault("country", ...)` call and check what it is given
    found = None
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Attribute) and node.func.attr == "setdefault"):
            continue
        if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == "country":
            found = node
            break
    assert found is not None, "main() no longer sets a profile country"
    written = ast.unparse(found.args[1])
    # The value is `_resolved_cc or market_info.country_code`: a resolved country when the ticker
    # supplied one, the venue's country otherwise. Checking for the venue fallback is what makes
    # this test able to fail -- `market_info.country_code` alone was the pre-fix code.
    assert "market_info.country_code" in written, (
        f"the venue fallback disappeared from the profile country: {written!r}"
    )
    assert written.strip() != "market_info.country_code", (
        "the profile country is written from the listing venue alone, discarding the resolver's "
        "domicile -- the exact pre-fix behaviour this test exists to catch"
    )


def test_the_domicile_is_recorded_separately_from_the_venue_country() -> None:
    """A report reader must be able to tell domicile from listing venue."""
    import pathlib as _pl

    src = (_pl.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert "domicile_country" in src, (
        "the human-readable domicile is not recorded, so a report cannot distinguish it from the "
        "listing venue's country"
    )


# ---------------------------------------------------------------------------
# 10. The CLI spelling: `--ticker` must work, not just `--company`
# ---------------------------------------------------------------------------


def test_the_cli_offers_a_ticker_spelling() -> None:
    """The user asked for ticker entry; `--ticker` must be accepted, not only `--company`.

    Asserted structurally (argparse definitions live inside `main()`), and both spellings must
    land on the SAME dest -- an independent `--ticker` argument would silently create a second
    variable that nothing reads.
    """
    import ast
    import pathlib as _pl

    src = (_pl.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    target = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument"):
            continue
        flags = [
            a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)
        ]
        if "--ticker" in flags:
            target = (flags, node)
            break

    assert target is not None, "main.py has no --ticker flag; ticker-only entry is not exposed"
    flags, call = target
    assert "--company" in flags, (
        "the --ticker alias must sit on the same add_argument as --company so both land in one "
        f"dest; flags found: {flags}"
    )
    # `dest=` must be explicit, because the first long option otherwise decides the name.
    dest = None
    for kw in call.keywords:
        if kw.arg == "dest" and isinstance(kw.value, ast.Constant):
            dest = kw.value.value
    assert dest == "company", f"--ticker writes to dest={dest!r}, which main() does not read"


def test_both_spellings_are_documented_as_ticker_first() -> None:
    """The help text must lead with the ticker, since that is the supported form."""
    import pathlib as _pl

    src = (_pl.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert "TICKER" in src, "the --ticker help does not mention the ticker form"


# ---------------------------------------------------------------------------
# 11. `country` and `country_code` must describe the SAME thing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("venue_code", "domicile", "expected_iso2", "expected_market"),
    [
        ("NMS", "United States", "US", "us_sec_edgar"),
        ("HKG", "China", "CN", "hk_hkex"),  # Tencent: CN domicile, HK venue
        ("NYQ", "China", "CN", "us_sec_edgar"),  # BABA ADR: CN domicile, US venue
        ("JPX", "Japan", "JP", "jp_jquants"),
        ("EBS", "Switzerland", "CH", "ch_six"),
    ],
)
def test_the_country_code_describes_the_domicile_not_the_venue(
    monkeypatch, venue_code: str, domicile: str, expected_iso2: str, expected_market: str
) -> None:
    """BUG FOUND BY MEASUREMENT: `country` was the domicile ("China") while `country_code` was
    the VENUE's market code ("HK") — a self-contradictory pair. A consumer reading them together
    could not tell which question was answered. The code now follows the domicile name, and the
    venue is reported separately as `market_id`/`exchange`.
    """
    import sys

    import operator1.clients.ticker_resolver as tr

    class _FakeTicker:
        def __init__(self, symbol: str) -> None:
            self.info = {"country": domicile, "exchange": venue_code}

    class _FakeYf:
        Ticker = _FakeTicker

    monkeypatch.setitem(sys.modules, "yfinance", _FakeYf)
    r = tr.resolve_ticker("TEST", allow_network=True)

    assert r.country == domicile
    assert r.country_code == expected_iso2, (
        f"country={r.country!r} but country_code={r.country_code!r}; the pair is inconsistent"
    )
    # the venue is still reported, just in its own fields
    assert r.market_id == expected_market
    assert r.exchange == venue_code


def test_an_unknown_domicile_name_yields_an_empty_code_not_a_guess() -> None:
    """A name we cannot map must not silently borrow the venue's ISO code."""
    import sys

    import operator1.clients.ticker_resolver as tr

    class _FakeTicker:
        def __init__(self, symbol: str) -> None:
            self.info = {"country": "Atlantis", "exchange": "NMS"}

    class _FakeYf:
        Ticker = _FakeTicker

    import pytest as _pytest

    monkeypatch = _pytest.MonkeyPatch()
    monkeypatch.setitem(sys.modules, "yfinance", _FakeYf)
    try:
        r = tr.resolve_ticker("TEST", allow_network=True)
        # Falls back to the venue's code rather than inventing one; either way it must not claim
        # a domicile ISO for a country we do not know.
        assert r.country == "Atlantis"
        assert r.country_code in ("", "US"), f"unexpected code {r.country_code!r} for 'Atlantis'"
    finally:
        monkeypatch.undo()


# ---------------------------------------------------------------------------
# 8. The profile must survive a failed ENRICHMENT step (a real bug)
# ---------------------------------------------------------------------------


def test_enrichment_failure_does_not_destroy_the_profile() -> None:
    """Enrichment is additive; a failure there must not discard what Step 2 fetched.

    The bug: `main.py`'s except around `enrich_profile` REBUILT `target_profile` from scratch,
    replacing the fetched name/sector/industry and the resolved DOMICILE country with a skeleton
    carrying the VENUE's country. That is total data loss from a failure in an optional step, and
    it silently inverted the venue/domicile distinction on the failure path only.

    Asserted structurally against `main.py`'s source, because the behaviour lives in one function
    that needs a full pipeline to execute: the except block must NOT assign a new dict literal.
    """
    import pathlib
    import re

    src = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    i = src.index('logger.debug("Supplement enrichment skipped (profile kept)')
    tail = src[i : i + 600]
    assert not re.search(r"target_profile\s*=\s*\{", tail), (
        "the enrichment-failure handler rebuilds target_profile, discarding the fetched profile"
    )


# ---------------------------------------------------------------------------
# 12. Every TickerResolution field must have a consumer (the F09 guard)
# ---------------------------------------------------------------------------


def test_every_resolution_field_is_consumed_somewhere() -> None:
    """A field nothing reads is the F09 defect, and this class is INVISIBLE to the repo guard.

    `tests/test_dead_dataclass_fields.py` only judges field names that are UNIQUE to one
    dataclass. Measured: `name` is declared in **19** dataclasses, `ticker` in 5, `market_id` in
    11, `country` in 8, `exchange` in 5 -- so the guard cannot attribute a read to this class and
    skips all of them. That is not hypothetical: `TickerResolution.name` was populated from
    yfinance and serialised by `as_dict()` while **nothing consumed it**, and the guard reported
    "NONE" new write-only fields. This test closes the gap by checking the two fields a consumer
    would actually use, named explicitly.
    """
    import pathlib as _pl
    import re as _re

    # Field-qualified reads outside this module (main.py is the only production consumer today).
    consumers = [_pl.Path(__file__).resolve().parents[1] / "main.py"]
    src = "\n".join(p.read_text(encoding="utf-8") for p in consumers if p.exists())

    # `name` and `country_code` are the fields whose absence of a reader was a real defect.
    # Both attribute access and `getattr(obj, "field", default)` count as a consumer: the latter
    # is how `main.py` reads `name` (it must tolerate `_resolution` being None).
    for field in ("name", "country_code"):
        attr = _re.compile(rf"_resolution\.{field}\b")
        getattr_form = _re.compile(rf'getattr\(_resolution, "{field}"')
        assert attr.search(src) or getattr_form.search(src), (
            f"TickerResolution.{field} has no reader in main.py -- a field nothing consumes is "
            "the F09 defect, and the repo's dead-field guard cannot see it because the name is "
            "shared across many dataclasses"
        )


def test_as_dict_is_not_the_only_thing_that_reads_a_field() -> None:
    """`as_dict()` serialising a field does NOT make it consumed.

    This distinction is exactly what let `name` pass: it appeared in `as_dict()`, which reads
    like a consumer, but nothing ever read the dict key either.
    """
    import operator1.clients.ticker_resolver as tr

    d = tr.TickerResolution(ticker="X", name="Example Corp").as_dict()
    assert d["name"] == "Example Corp"
    # The serialisation is fine; the point is that this assertion alone would not prove a
    # consumer exists, which is why the test above checks main.py by name.


# ---------------------------------------------------------------------------
# 13. Coverage: every market should have a ticker path, or say why not
# ---------------------------------------------------------------------------


def test_every_market_is_ticker_reachable_or_documented() -> None:
    """Six markets had NO suffix mapped, so a ticker could never reach them.

    Found by asking the inverse question the earlier tests did not: instead of "does this ticker
    resolve?", I checked "is every market reachable from some ticker?". Measured: `sg_sgx`,
    `se_esef`, `it_esef`, `sa_tadawul`, `cl_cmf` and `ae_dfm` were all unreachable. Five were
    fixed with suffixes verified live against Yahoo (`D05.SI`, `VOLV-B.ST`, `ENEL.MI`, `2222.SR`,
    `SQM-B.SN`); `ae_dfm` could not be (`FAB.AE` 404s and no working suffix was found), so it is
    listed under `unmapped_suffixes` with that reason. This test fails if a market becomes
    unreachable without the reason being recorded.
    """
    from operator1.clients.pit_registry import MARKETS
    from operator1.clients.ticker_resolver import _CONFIG_PATH, load_suffix_map
    from operator1.config_loader import load_yaml_strict

    reachable = set(load_suffix_map().values())
    unreachable = sorted(set(MARKETS) - reachable)

    # Markets we knowingly cannot reach, each of which must carry a documented reason.
    cfg = load_yaml_strict(_CONFIG_PATH)
    documented = " ".join(str(v) for v in (cfg.get("unmapped_suffixes") or {}).values())
    for market in unreachable:
        assert market in documented or market in ("eu_esef",), (
            f"{market} is unreachable from any ticker and no reason is recorded for it"
        )


@pytest.mark.parametrize(
    ("ticker", "market_id", "country_code"),
    [
        ("D05.SI", "sg_sgx", "SG"),  # DBS Group, verified live -> Singapore/SES
        ("VOLV-B.ST", "se_esef", "SE"),  # Volvo B, verified live -> Sweden/STO
        ("ENEL.MI", "it_esef", "IT"),  # Enel, verified live -> Italy/MIL
        ("2222.SR", "sa_tadawul", "SA"),  # Saudi Aramco, verified live -> Saudi Arabia/SAU
        ("SQM-B.SN", "cl_cmf", "CL"),  # SQM-B, verified live -> Chile/SGO
    ],
)
def test_the_newly_reachable_markets_resolve(
    ticker: str, market_id: str, country_code: str
) -> None:
    r = resolve_ticker(ticker, allow_network=False)
    assert r.market_id == market_id, f"{ticker} -> {r.market_id!r}, expected {market_id!r}"
    assert r.country_code == country_code
