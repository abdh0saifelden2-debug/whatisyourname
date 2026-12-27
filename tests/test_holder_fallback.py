"""R110: one MarketScreener holders fallback, not sixteen copies.

Sixteen wrappers each carried a byte-identical 20-line block in `get_holders()`
(hash `fa68e8296b` x16), while their surrounding `get_holders` bodies were 16
distinct implementations -- so the per-market logic is genuinely per-market and only
the FALLBACK was copied. Measured with `ast.unparse` + sha1 before extraction.
"""

from __future__ import annotations

import pathlib

from operator1.clients.holder_fallback import append_marketscreener_holders

_WRAPPERS = [
    "ae_dfm",
    "br_cvm_wrapper",
    "ca_sedar",
    "cl_cmf_wrapper",
    "cn_sse",
    "hk_hkex",
    "in_bse",
    "jp_jquants_wrapper",
    "kr_dart_wrapper",
    "mx_bmv",
    "sa_tadawul",
    "sg_sgx",
    "tw_mops_wrapper",
    "uk_ch_wrapper",
    "us_edgar",
    "za_jse",
]


def test_non_empty_holders_pass_through_untouched() -> None:
    """The original guard was `if not holders:` -- the helper must keep it."""
    h = [{"name": "existing"}]
    out = append_marketscreener_holders(h, "AAPL", cache_reader=None, market_id="m")
    assert out is h
    assert len(out) == 1


def test_empty_holders_still_returns_a_list() -> None:
    """With no network the fallback must degrade to the same empty list."""
    out = append_marketscreener_holders([], "AAPL", cache_reader=None, market_id="m")
    assert isinstance(out, list)


def test_the_company_name_comes_from_the_profile_cache_when_available() -> None:
    """The original block read `profile.json` for the name; keep that."""
    seen: list[tuple[str, str]] = []

    def reader(ident: str, fn: str) -> dict:
        seen.append((ident, fn))
        return {"name": "Apple Inc."}

    append_marketscreener_holders([], "AAPL", cache_reader=reader, market_id="m")
    assert seen == [("AAPL", "profile.json")]


def test_no_wrapper_carries_its_own_copy_of_the_fallback() -> None:
    """The guard: a private copy re-appearing is what this extraction prevents."""
    import ast

    offenders = []
    for name in _WRAPPERS:
        p = pathlib.Path(f"operator1/clients/{name}.py")
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src)
        inline = any(
            isinstance(n, ast.If) and "fetch_shareholders" in ast.unparse(n) for n in ast.walk(tree)
        )
        if inline:
            offenders.append(name)
        if "append_marketscreener_holders" not in src:
            offenders.append(f"{name}(no-helper-call)")
    assert not offenders, f"these wrappers carry their own MarketScreener block again: {offenders}"
