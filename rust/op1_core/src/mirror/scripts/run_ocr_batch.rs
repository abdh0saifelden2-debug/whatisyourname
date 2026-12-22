//! MIRROR of `scripts/run_ocr_batch.py`.
//! Run ONE OCR batch on Unilever PDF, save to cache, show results.
//! 
//! Usage:
//!     python scripts/run_ocr_batch.py          # processes next batch from cache
//!     python scripts/run_ocr_batch.py --reset   # clear cache and start fresh
//! 
//! Each run processes 50 pages then exits. Re-run to continue.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

// no functions or classes in scripts/run_ocr_batch.py (data / re-export module)
