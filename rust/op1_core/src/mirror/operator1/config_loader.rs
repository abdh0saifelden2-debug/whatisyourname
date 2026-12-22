//! MIRROR of `operator1/config_loader.py`.
//! Load YAML configuration files from the config/ directory.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Raised when a config file declares the same mapping key twice.
pub struct DuplicateKeyError {
    // TODO: fields from the Python implementation
}

/// ``SafeLoader`` that refuses duplicate mapping keys.
pub struct _UniqueKeyLoader {
    // TODO: fields from the Python implementation
}

/// python: def _reject_duplicate_keys(loader, node, deep)
pub fn r__reject_duplicate_keys() -> pyo3::PyResult<()> { todo!("port operator1/config_loader.py::_reject_duplicate_keys") }

/// Parse a YAML file, refusing duplicate mapping keys.
/// python: def load_yaml_strict(path)
pub fn r_load_yaml_strict() -> pyo3::PyResult<()> { todo!("port operator1/config_loader.py::load_yaml_strict") }

/// Load a YAML config by name (without extension).
/// python: def load_config(name, reload)
pub fn r_load_config() -> pyo3::PyResult<()> { todo!("port operator1/config_loader.py::load_config") }

/// Convenience accessor for ``config/global_config.yml``.
/// python: def get_global_config()
pub fn r_get_global_config() -> pyo3::PyResult<()> { todo!("port operator1/config_loader.py::get_global_config") }

