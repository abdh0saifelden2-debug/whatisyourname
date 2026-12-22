# Rust core for Operator 1 (plan B, file-for-file)

This directory is the Rust mirror of the Python repository: **one `.rs` file per
`.py` file**, under `op1_core/src/mirror/`.

## What is real code today

| File | Status | Notes |
|---|---|---|
| `op1_core/src/lib.rs` | converted | `validate_profile` — the R204 contract check, primary path |
| `op1_core/src/mirror/operator1/json_safe.rs` | converted | `safe_float` — R218, parity-proved against the Python original |
| every other file under `src/mirror/` | **stub** | generated scaffold: real signatures, `todo!()` bodies |

`rust/MIRROR_MANIFEST.json` is the source of truth for which files are
converted (`"status": "converted"`) versus still stubs (`"status": "stub"`).

## Layout

```
rust/
  op1_core/
    Cargo.toml          crate manifest (pyo3 extension)
    pyproject.toml      maturin build backend
    src/lib.rs          the PyO3 module: validate_profile, safe_float
    src/mirror/         one .rs per .py (mirror of the python tree)
  MIRROR_MANIFEST.json  python -> rust map + per-file status
  .gitignore
```

## Building

The toolchain is not installed by default. It needs `rustup` (rustc) and
`maturin`; both are user-local and need no sudo:

```bash
curl -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path --profile minimal
.venv/bin/python -m pip install maturin
```

Then:

```bash
cd rust/op1_core
cargo build --release                       # compile the crate
cargo test --release                        # Rust-side unit guards
../../.venv/bin/python -m maturin build --release --out dist
../../.venv/bin/python -m pip install --force-reinstall dist/op1_core-*.whl
```

## Regenerating the mirror

```bash
.venv/bin/python scripts/rust_mirror.py
```

The generator **will not overwrite a file whose status is `converted`** — a
hand-converted body must never be lost. To convert a file: edit the `.rs`,
set its manifest entry to `"status": "converted"`, and re-run the generator to
confirm it is left alone.

## The safety rule that matters

Every converted function must be **behaviourally identical** to the Python it
replaces. That is not a hope — it is tested:

* `tests/test_report_producer_handoff.py::test_rust_and_python_validators_agree`
* `tests/test_report_producer_handoff.py::test_rust_safe_float_matches_python`

If the extension is not installed (e.g. in CI), the Python implementations run
as the fallback; the two paths are kept in step by those tests.

## What is not done

The numeric core is untouched. 611 imports of numpy/pandas/scipy/sklearn/torch
across the Python tree would have to be re-implemented against `polars`,
`ndarray`, `linfa`, `tch-rs`, `std::net` etc. That is a rewrite, not a
conversion, and it is where the remaining work is.
