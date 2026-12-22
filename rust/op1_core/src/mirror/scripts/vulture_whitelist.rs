//! MIRROR of `scripts/vulture_whitelist.py`.
//! Vulture whitelist: the four 100%-confidence findings that are deliberate.
//! 
//! How vulture uses this file: the names/attributes referenced below are treated as USED,
//! so vulture stops reporting them. A whitelist entry is a CLAIM that the finding is
//! intentional -- so each one carries its reason, and `scripts/gate.sh` passes this file to
//! vulture so the reasons travel with the suppression rather than being typed nowhere.
//! 
//! Do not add an entry to silence a finding you have not read. Every entry here was read
//! and is recorded in plans/repo-wide-review-ledger.md.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

// no functions or classes in scripts/vulture_whitelist.py (data / re-export module)
