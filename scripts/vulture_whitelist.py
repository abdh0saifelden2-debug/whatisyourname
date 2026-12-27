"""Vulture whitelist: the four 100%-confidence findings that are deliberate.

How vulture uses this file: the names/attributes referenced below are treated as USED,
so vulture stops reporting them. A whitelist entry is a CLAIM that the finding is
intentional -- so each one carries its reason, and `scripts/gate.sh` passes this file to
vulture so the reasons travel with the suppression rather than being typed nowhere.

Do not add an entry to silence a finding you have not read. Every entry here was read
and is recorded in plans/repo-wide-review-ledger.md.
"""

# --- main.py:374 `interactive` -------------------------------------------------
# `_run_personal_data_checks(..., interactive=not args.company)` passes it, and the
# function body is `pass` -- so the argument is unused because the WHOLE GUARD is a
# no-op placeholder, not because the argument is dead. Ledger R116: the docstring now
# says "NO-OP PLACEHOLDER" instead of the false "API keys ... prompted at startup".
# Kept in the signature because the call site documents the intent of a future guard.
interactive  # noqa: B018, F821  (vulture reads this as a USE)

# --- operator1/steps/verify_identifiers.py:37 `fmp_client` ----------------------
# Documented "Legacy parameter, kept for backward compatibility. Ignored in the new
# PIT architecture", and tests/test_phase2_ingestion.py:35 passes it positionally.
# Removing it would break a documented compatibility seam (ledger R114).
fmp_client  # noqa: B018, F821  (vulture reads this as a USE)

# --- NOT suppressible here (vulture cannot whitelist these by name) ------------
# RETIRED in R228: `operator1/models/monte_carlo.py:2714 assert best is not None` used to
#   be recorded here as deliberate. R114's measurement was correct but its conclusion was
#   not: the assert was only "load-bearing" because deleting it *alone* orphaned `best`,
#   whose `best = result` was itself a dead store inside a `while True` whose every path
#   returns. mypy reports 12 errors for the file with the assert and 12 without (re-measured
#   in R228), so nothing needed it. Both were deleted and `tests/test_unreachable_code_guard.py`
#   now fails on any statement after a break-free `while True`.
#   The reason it went unseen for R1-R227 is R229: this file is only read by vulture, and
#   the gate's vulture stage was skipping itself (see scripts/gate.sh stage 5/8).
# dashboard.py:1863 `if False:` -- reported as "unsatisfiable 'if'". The 59-line block
#   is the ONLY Kaggle dispatch path, kept behind the flag because Kaggle mode is
#   switched off above (upstream Kaggle/kaggle-cli#1169 never dispatches the queue).
#   Rule-6 outcome is written at the site. Ledger R109.

# --- tests: four names vulture cannot know are API-required --------------------
# These are FALSE POSITIVES: the parameter is unused IN THE BODY because the caller
# supplies it by protocol, not because it is dead.

# tests/test_health_check.py:126 -- `mock_pit_registry` is a @pytest.fixture; pytest
# injects it by NAME. Unused in the body because the fixture's side effect (monkeypatching
# pit_registry.MARKETS) is what the test wants.
mock_pit_registry  # noqa: B018, F821

# tests/test_walk_forward_cli.py:64 -- `cli_available` is a module-scoped @pytest.fixture
# that asserts the CLI imports at all; it is a guard, not a value.
cli_available  # noqa: B018, F821

# tests/test_wrapper_smoke.py:443 -- `signum` is the first argument of a `signal.signal`
# handler; the handler is installed with `signal.signal(signal.SIGALRM, _timeout)`, so the
# signature `(signum, frame)` is the API's, not ours.
signum  # noqa: B018, F821

# tests/test_kaggle_runner.py:509 -- `file_pattern` is part of the signature of
# `api.kernels_output`, which this function monkeypatches.
file_pattern  # noqa: B018, F821

# tests/test_horizon_vocabulary.py -- `_restore_freq` is an autouse @pytest.fixture that
# puts freq_constants' thread-local back; it takes no argument, so the only reason it
# looks unused is that pytest injects it by NAME.
_restore_freq  # noqa: B018, F821

# --- decorator-registered: vulture cannot see the registration ------------------
# `main_page` is the NiceGUI route handler registered by `@ui.page("/")` in
# dashboard.py:4174. The decorator IS the caller; nothing else names it.
main_page  # noqa: B018, F821

# --- pytest hooks and an unused-but-working fixture (ledger R170) ---------------
# These three are conftest-level registrations. pytest calls them by NAME, so
# there is no call site for vulture to find -- which is why R117 whitelisted four
# other name-injected fixtures for exactly this reason.

# tests/conftest.py:140 -- pytest calls `pytest_addoption(parser)` itself, before
# collection. Proven live, not assumed: `pytest --collect-only -q --run-network`
# succeeds while the control `--definitely-not-a-flag` exits 4 with
# "unrecognized arguments", so the option is really registered by this function.
pytest_addoption  # noqa: B018, F821

# tests/conftest.py:149 -- pytest calls `pytest_collection_modifyitems(config, items)`
# itself to apply the network-test skip markers. Same registration mechanism.
pytest_collection_modifyitems  # noqa: B018, F821

# tests/conftest.py:119 -- `aapl_profile` is a session-scoped @pytest.fixture with NO
# consumer today, and it is NOT dead: a probe test taking `aapl_profile` as a
# parameter passes, so the fixture is injectable and would work the moment a test
# asked for it (ledger R170). It is the one member of the golden-data trio
# (`aapl_cache`, `aapl_statements`, `aapl_profile`) that nothing uses yet; deleting
# it would remove the working half of an interface rather than dead code.
aapl_profile  # noqa: B018, F821

# tests/test_resample_prep_idempotence.py:86 -- `@pytest.fixture(autouse=True)`, so
# pytest calls it for every test in that file and there is no call site (ledger
# R171). AST-confirmed decorator: `pytest.fixture(autouse=True)`. Not dead code --
# removing it would stop the log silencing that file depends on.
_quiet  # noqa: B018, F821
