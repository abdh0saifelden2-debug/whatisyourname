"""The company taxonomy and the whale registry must describe what is really there.

Two incomplete ideas are made concrete here.

**Taxonomy.** ``is_private_company`` collapsed three questions into one boolean --
its own docstring admitted it meant *"either private, delisted, or the OHLCV fetch
failed"*. Those have different correct responses, and a transient fetch failure
switched the pipeline onto equity-value proxies. ``operator1/company_class.py``
splits them: disclosure, pricing, size.

**Whale registry.** ``whale_competitors.yml`` is a mega-cap registry whose
`market:` field only the international entries carried, and whose
``_load_static_competitors`` computed the target's industry and discarded it --
so ``technology/semiconductors`` and ``technology/software`` were one bucket.
"""

from __future__ import annotations

import pathlib

import numpy as np
import pandas as pd
import pytest
import yaml

from operator1.company_class import (
    WHALE_THRESHOLD,
    CompanyClass,
    Disclosure,
    Pricing,
    SizeTier,
    classify_company,
    size_tier_for,
)

_CONFIG_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _priced(cap: float | None = None, rows: int = 100) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=rows, freq="B")
    data: dict[str, object] = {"close": np.linspace(100, 110, rows)}
    if cap is not None:
        data["market_cap"] = cap
    return pd.DataFrame(data, index=idx)


# ---------------------------------------------------------------------------
# Size tiers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cap", "expected"),
    [
        (3e12, SizeTier.WHALE),
        (WHALE_THRESHOLD, SizeTier.WHALE),  # boundary is inclusive
        (WHALE_THRESHOLD - 1, SizeTier.LARGE),
        (50e9, SizeTier.LARGE),
        (5e9, SizeTier.MID),
        (500e6, SizeTier.SMALL),
        (100e6, SizeTier.MICRO),
    ],
)
def test_size_tiers(cap: float, expected: SizeTier) -> None:
    assert size_tier_for(cap) is expected


def test_missing_cap_is_unknown_not_micro() -> None:
    """An absent cap usually means the price source failed.

    Assigning it `micro` would make a fetch failure look like a small company,
    which is the kind of silent misclassification this module exists to stop.
    """
    assert size_tier_for(None) is SizeTier.UNKNOWN
    assert size_tier_for(0) is SizeTier.UNKNOWN
    assert size_tier_for(-1) is SizeTier.UNKNOWN
    assert size_tier_for("not a number") is SizeTier.UNKNOWN


def test_whale_boundary_agrees_with_monte_carlo() -> None:
    """The floor in monte_carlo uses >= 200e9; the tier must not contradict it."""
    from operator1.models.monte_carlo import get_mcap_survival_floor

    assert get_mcap_survival_floor(WHALE_THRESHOLD) == pytest.approx(0.92)


# ---------------------------------------------------------------------------
# The three axes are independent
# ---------------------------------------------------------------------------


def test_priced_large_cap_is_listed() -> None:
    result = classify_company(_priced(50e9), market_id="us_sec_edgar")
    assert result.pricing is Pricing.PRICED
    assert result.disclosure is Disclosure.LISTED
    assert result.size is SizeTier.LARGE
    assert result.is_whale is False
    assert result.uses_proxies is False


def test_unpriced_undelcared_says_all_three_possibilities() -> None:
    """The defect: one boolean for three situations.

    The reason must not claim the company IS private -- only that the evidence
    cannot distinguish private from delisted from a failed fetch.
    """
    bare = pd.DataFrame({"total_equity": np.linspace(1e9, 1.1e9, 100)})
    result = classify_company(bare, market_id="us_sec_edgar")

    assert result.pricing is Pricing.UNPRICED
    assert result.disclosure is Disclosure.UNKNOWN, "must not assert 'private' without evidence"
    lowered = result.reason.lower()
    for word in ("private", "delisted", "fetch"):
        assert word in lowered, f"reason does not mention {word}: {result.reason}"
    assert result.uses_proxies is True


def test_declared_private_is_private() -> None:
    bare = pd.DataFrame({"total_equity": np.linspace(1e9, 1.1e9, 100)})
    result = classify_company(bare, profile={"disclosure": "private"})
    assert result.disclosure is Disclosure.PRIVATE
    assert "declared" in result.reason


# ---------------------------------------------------------------------------
# The whale distinction: size AND international reach
# ---------------------------------------------------------------------------


def test_whale_requires_size_and_international_peers() -> None:
    big = _priced(3e12)
    result = classify_company(
        big,
        market_id="us_sec_edgar",
        peer_markets=("us_sec_edgar", "tw_mops", "kr_dart"),
    )
    assert result.size is SizeTier.WHALE
    assert result.is_whale is True
    assert "international" in result.reason


def test_mega_cap_alone_is_not_a_whale() -> None:
    """A purely domestic mega-cap is not the distinction the registry draws.

    Its `market:` field exists on Samsung and TSMC entries precisely because
    those are foreign listings; ignoring reach would make the field meaningless.
    """
    big = _priced(3e12)
    result = classify_company(big, market_id="us_sec_edgar", peer_markets=("us_sec_edgar",))

    assert result.size is SizeTier.WHALE, "still whale-sized"
    assert result.is_whale is False, "but not international"
    assert "not international" in result.reason


def test_every_classification_states_a_reason() -> None:
    for kwargs in ({}, {"market_id": "us_sec_edgar"}, {"profile": {"disclosure": "private"}}):
        result = classify_company(_priced(5e9), **kwargs)
        assert isinstance(result, CompanyClass)
        assert result.reason.strip(), "reason must never be empty"
        assert result.describe()


# ---------------------------------------------------------------------------
# The whale registry's contract
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def registry() -> dict:
    data = yaml.safe_load((_CONFIG_ROOT / "config" / "whale_competitors.yml").read_text())
    assert isinstance(data, dict)
    return data


def _entries(registry: dict) -> list[dict]:
    return [
        comp
        for industries in registry.values()
        for companies in industries.values()
        for comp in companies
    ]


def test_every_entry_declares_market_and_cap_tier(registry: dict) -> None:
    """Both fields were optional, which meant nothing could test them."""
    missing = [
        c.get("ticker") for c in _entries(registry) if not c.get("market") or not c.get("cap_tier")
    ]
    assert not missing, f"entries missing market/cap_tier: {missing}"


def test_every_entry_declares_a_name(registry: dict) -> None:
    missing = [c.get("ticker") for c in _entries(registry) if not c.get("name")]
    assert not missing, f"entries missing a name: {missing}"


def test_registry_keeps_international_listings(registry: dict) -> None:
    """Without foreign listings the registry cannot express 'international whale'."""
    markets = {c["market"] for c in _entries(registry)}
    assert len(markets) > 1, f"registry has no international entries: {markets}"


def test_registry_cap_tiers_are_whale(registry: dict) -> None:
    """Every company here is a mega-cap by construction; say so per entry."""
    tiers = {c["cap_tier"] for c in _entries(registry)}
    assert tiers == {"whale"}, f"unexpected tiers: {tiers}"


# ---------------------------------------------------------------------------
# Static competitor matching
# ---------------------------------------------------------------------------


def test_industry_match_outranks_sector_only() -> None:
    """The defect: the normalised industry was computed and discarded.

    Before the fix every candidate scored 85 whether or not its industry matched,
    so `technology/semiconductors` and `technology/software` were one bucket.
    """
    from operator1.steps.entity_discovery import _load_static_competitors

    result = _load_static_competitors("NVDA", "technology", "semiconductors")
    assert result, "no candidates returned"

    scores = [e.match_score for e in result]
    assert scores == sorted(scores, reverse=True), "results are not ranked by score"
    assert 85 in scores, "no sector+industry match was found"
    assert scores[0] == 85, "a sector-only match outranked an industry match"


def test_matching_is_deterministic_for_a_given_input() -> None:
    """A cap that follows YAML order means an edit can silently evict a competitor."""
    from operator1.steps.entity_discovery import _load_static_competitors

    first = [e.ticker for e in _load_static_competitors("NVDA", "technology", "semiconductors")]
    second = [e.ticker for e in _load_static_competitors("NVDA", "technology", "semiconductors")]
    assert first == second


def test_target_excludes_itself() -> None:
    from operator1.steps.entity_discovery import _load_static_competitors

    result = _load_static_competitors("AAPL", "technology", "hardware")
    assert "AAPL" not in {e.ticker for e in result}


def test_unmatched_sector_returns_nothing_rather_than_everything() -> None:
    """A miss must be a miss, not an accidental full-registry dump."""
    from operator1.steps.entity_discovery import _load_static_competitors

    assert _load_static_competitors("XYZ", "pharmaceuticals_biotech", "oncology_rare_disease") == []
