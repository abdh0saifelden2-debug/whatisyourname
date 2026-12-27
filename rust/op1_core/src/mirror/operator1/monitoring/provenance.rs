//! MIRROR of `operator1/monitoring/provenance.py` -- **CONVERTED: the secret
//! redaction pair (`_looks_like_secret`, `_redact_argv`)**.
//!
//! Records what produced a run: argv, env subset, package versions. The reason
//! this module exists is that provenance is persisted, so a credential on the
//! command line must not be written down.
//!
//! Rust fits because the rule is purely text: length, character classes and a
//! fixed needle list. The redaction is a security property, so having it in one
//! typed place (and pinned by a parity test against the Python original) is the
//! point.

#![allow(dead_code)]

use pyo3::prelude::*;

/// The replacement for anything that looks like a credential.
pub const REDACTED: &str = "<redacted>";

/// Case-insensitive needles that mark a flag as carrying a secret.
const SECRET_NEEDLES: [&str; 6] = [
    "key", "token", "secret", "password", "credential", "passwd",
];

fn token_mentions_secret(token: &str) -> bool {
    let lower = token.to_lowercase();
    SECRET_NEEDLES.iter().any(|n| lower.contains(n))
}

/// Heuristic for a standalone credential on the command line.
///
/// Mirrors the Python exactly: shorter than 32 characters or containing a space
/// is not a credential; a path or URL is not either; otherwise a mix of upper
/// and lower case, or any digit, marks it.
#[pyfunction]
pub fn looks_like_secret(token: &str) -> bool {
    if token.chars().count() < 32 || token.contains(' ') {
        return false;
    }
    let has_upper = token.chars().any(char::is_uppercase);
    let has_lower = token.chars().any(char::is_lowercase);
    let has_digit = token.chars().any(|c| c.is_ascii_digit());
    // A path or url of 32+ chars is common and not a credential.
    if token.starts_with('-') || token.starts_with('/') || token.starts_with('.') {
        return false;
    }
    if token.contains("://") {
        return false;
    }
    (has_upper && has_lower) || has_digit
}

/// Return `(safe_argv, was_redacted)`.
///
/// The shapes handled are the three Python handled: a secret *flag* with an
/// inline value (`--api-key=abc`), a secret flag followed by a separate value
/// (the next token is replaced), and a standalone credential-looking token.
#[pyfunction]
pub fn redact_argv(argv: Option<Vec<String>>) -> (Vec<String>, bool) {
    let Some(argv) = argv else {
        return (Vec::new(), false);
    };
    if argv.is_empty() {
        return (Vec::new(), false);
    }
    let mut out: Vec<String> = Vec::new();
    let mut redacted = false;
    let mut skip_next = false;
    for token in &argv {
        if skip_next {
            out.push(REDACTED.to_string());
            redacted = true;
            skip_next = false;
            continue;
        }
        if token.starts_with('-') && token_mentions_secret(token) {
            // `--api-key=value` carries the value inline.
            if let Some((flag, _value)) = token.split_once('=') {
                out.push(format!("{flag}={REDACTED}"));
                redacted = true;
            } else {
                out.push(token.clone());
                skip_next = true;
            }
            continue;
        }
        if looks_like_secret(token) {
            out.push(REDACTED.to_string());
            redacted = true;
            continue;
        }
        out.push(token.clone());
    }
    (out, redacted)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn short_tokens_are_never_secrets() {
        assert!(!looks_like_secret("abc123"));
        assert!(!looks_like_secret("a".repeat(31).as_str()));
    }

    #[test]
    fn paths_and_urls_are_not_secrets() {
        let long_path = "/home/user/".to_string() + &"x".repeat(40);
        assert!(!looks_like_secret(&long_path));
        let url = "https://example.com/".to_string() + &"A1".repeat(20);
        assert!(!looks_like_secret(&url));
    }

    #[test]
    fn a_mixed_case_or_digit_bearing_long_token_is_a_secret() {
        assert!(looks_like_secret("AbCdEfGhIjKlMnOpQrStUvWxYz012345"));
    }

    #[test]
    fn inline_flag_value_is_redacted() {
        let (out, red) = redact_argv(Some(vec!["--api-key=supersecret".to_string()]));
        assert!(red);
        assert_eq!(out, vec![format!("--api-key={REDACTED}")]);
    }

    #[test]
    fn separate_flag_value_redacts_the_next_token() {
        let (out, red) = redact_argv(Some(vec!["--token".to_string(), "abc".to_string()]));
        assert!(red);
        assert_eq!(out, vec!["--token".to_string(), REDACTED.to_string()]);
    }

    #[test]
    fn a_plain_arg_is_untouched() {
        let (out, red) = redact_argv(Some(vec!["--market".to_string(), "AAPL".to_string()]));
        assert!(!red);
        assert_eq!(out, vec!["--market".to_string(), "AAPL".to_string()]);
    }
}
