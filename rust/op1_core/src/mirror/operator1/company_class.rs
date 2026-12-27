//! MIRROR of `operator1/company_class.py`.
//! What kind of company is this run about?
//! 
//! Three distinct questions were being answered by one boolean, and the result was
//! misleading in a way that mattered:
//! 
//! * ``is_private_company(cache)`` returns True when the cache holds fewer than five
//!   non-NaN ``close`` values -- and its own docstring admits that means *"the
//!   company is either private, delisted, or the OHLCV fetch failed"*. Those are
//!   three different situations with three different correct responses, behind one
//!   flag. A transient network failure reclassified a public company as private and
//!   switched the pipeline onto equity-value proxies.
//! * ``config/whale_competitors.yml`` is a mega-cap registry, but nothing in the code
//!   could say "this target is a whale"; the concept existed only as an if-branch
//!   inside ``_load_static_competitors``.
//! * ``get_mcap_survival_floor(market_cap)`` holds the repo's only explicit size
//!   tiers, buried in ``monte_carlo`` and returning a probability floor rather than a
//!   classification. Four other files hardcode their own notion of "mega-cap" in
//!   comments with no shared definition.
//! 
//! This module separates the three axes and gives each a name, so "what kind of
//! company is this?" has one answer, in one place, with a stated reason.
//! 
//! The three axes
//! --------------
//! ``Disclosure``  does the company file financial statements?  (listed / private)
//! ``Pricing``     do we actually hold price data for it?      (priced / unpriced)
//! ``SizeTier``    how large is it, by market cap?             (micro .. whale)
//! 
//! They are independent. A listed company can be unpriced (fetch failed); a private
//! company is normally unpriced but that is a consequence, not a definition.
//! 
//! Why ``whale`` needs two conditions
//! ----------------------------------
//! Market cap alone makes a purely domestic mega-cap a whale, which is not the
//! distinction the registry exists to draw: ``whale_competitors.yml`` carries a
//! ``market:`` field on entries like Samsung (kr_dart) and TSMC (tw_mops) precisely
//! because those are *internationally* listed. ``is_whale`` therefore requires size
//! at or above the whale threshold **and** a market other than the target's own.
//! 
//! Every input already exists in the cache or the profile. Nothing here performs I/O,
//! so a classifier call cannot fail because a network request did -- the same rule
//! the static registry was written under ("Zero API calls, zero LLM calls").
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Whether the company files public financial statements.
pub struct Disclosure {
    // TODO: fields from the Python implementation
}

/// Whether this run actually holds price data -- independent of disclosure.
pub struct Pricing {
    // TODO: fields from the Python implementation
}

/// Market-cap tier, after the Fama-French size-quintile framing.
pub struct SizeTier {
    // TODO: fields from the Python implementation
}

/// The three axes, plus the reason they were resolved this way.
pub struct CompanyClass {
    // TODO: fields from the Python implementation
}

impl CompanyClass {
    /// python: def uses_proxies(self)
    pub fn r_uses_proxies(&self) -> pyo3::PyResult<()> { todo!("port operator1/company_class.py::CompanyClass.uses_proxies") }
    /// python: def describe(self)
    pub fn r_describe(&self) -> pyo3::PyResult<()> { todo!("port operator1/company_class.py::CompanyClass.describe") }
}

/// Classify *market_cap* (USD) into a :class:`SizeTier`.
/// python: def size_tier_for(market_cap)
pub fn r_size_tier_for() -> pyo3::PyResult<()> { todo!("port operator1/company_class.py::size_tier_for") }

/// Count non-NaN ``close`` values, or 0 when there is no close column.
/// python: def _price_rows(cache)
pub fn r__price_rows() -> pyo3::PyResult<()> { todo!("port operator1/company_class.py::_price_rows") }

/// Latest market cap from the cache, falling back to the profile.
/// python: def _market_cap(cache, profile)
pub fn r__market_cap() -> pyo3::PyResult<()> { todo!("port operator1/company_class.py::_market_cap") }

/// Answer all three axes for this run, with a stated reason.
/// python: def classify_company(cache, profile, market_id, peer_markets)
pub fn r_classify_company() -> pyo3::PyResult<()> { todo!("port operator1/company_class.py::classify_company") }

