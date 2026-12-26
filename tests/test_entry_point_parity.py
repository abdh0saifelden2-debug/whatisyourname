"""The two entry points must not diverge silently.

``main.py`` and ``backtest_runner.py`` both apply the same 17 feature steps.
Nothing declared that sequence, nothing compared the two, and the repo has paid
for this shape **13 times**: ``fix-guide-extract-stage-1-into-shared-sub-stages-
eliminate-parity-bugs.md`` records 13 separate parity-fix commits for
``backtest_runner.py``, every one of them "one path was edited, the other was
not".

Measured today, the divergence **already exists**: the two files apply
``compute_peer_ranking`` and ``compute_news_sentiment`` in the opposite order.

* ``main.py``           — line 2385 then 2413
* ``backtest_runner.py`` — line 1359 then 1417

It is harmless *as of this commit* because the two steps are independent
(``news_sentiment`` reads nothing ``peer_ranking`` writes and vice versa —
verified by column analysis in ``plans/qlib-structure-round3-plan.md`` PART 9).
That is a coincidence, not a guarantee. These tests turn it into an invariant:
the order may differ only where it is **declared** to, and any new divergence
fails here instead of in a backtest six months from now.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from operator1.features.steps import MAIN_PIPELINE_ORDER, step_names

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Steps whose relative order the two entry points are permitted to differ on,
#: with the reason. Empty-by-default is the point: adding an entry here is a
#: deliberate act with a justification, not an accident nobody noticed.
#:
#: These two are independent — neither reads what the other writes — so their
#: relative order cannot change a result today. Recorded rather than fixed
#: because unifying the call sites is rung 3 proper, which touches production
#: paths and needs its own byte-identical-output gate.
_DECLARED_ORDER_EXEMPTIONS: dict[frozenset[str], str] = {
    frozenset({"compute_peer_ranking", "compute_news_sentiment"}): (
        "independent steps: peer_ranking writes peer_rank_composite/label/"
        "is_missing_peer_rank; news_sentiment reads none of them, and peer_ranking "
        "reads none of news_sentiment's sentiment_*/policy_risk_* columns"
    ),
}


def _first_line_of(call_name: str, path: pathlib.Path) -> int | None:
    """Line number of the first call to *call_name*, or None when absent."""
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    found: int | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name == call_name and (found is None or node.lineno < found):
                found = node.lineno
    return found


def _pipeline_order(path: pathlib.Path) -> list[str]:
    """Registered steps in the order *path* first calls them."""
    present = {name: _first_line_of(name, path) for name in step_names()}
    real = {n: line for n, line in present.items() if line is not None}
    return [n for n, _ in sorted(real.items(), key=lambda kv: kv[1])]


@pytest.fixture(scope="module")
def orders() -> dict[str, list[str]]:
    return {
        "main.py": _pipeline_order(_REPO_ROOT / "main.py"),
        "backtest_runner.py": _pipeline_order(_REPO_ROOT / "backtest_runner.py"),
    }


def test_both_entry_points_apply_the_same_steps(orders: dict[str, list[str]]) -> None:
    """A step present in one path and absent from the other is the classic parity bug."""
    main_steps = set(orders["main.py"])
    back_steps = set(orders["backtest_runner.py"])

    only_main = main_steps - back_steps
    only_back = back_steps - main_steps
    assert not only_main, f"applied by main.py but not backtest_runner.py: {sorted(only_main)}"
    assert not only_back, f"applied by backtest_runner.py but not main.py: {sorted(only_back)}"


def test_order_divergence_is_declared(orders: dict[str, list[str]]) -> None:
    """Any pairwise inversion must appear in ``_DECLARED_ORDER_EXEMPTIONS``.

    An undeclared inversion fails here. This is the test that would have caught
    the peer_ranking/news_sentiment swap the day it was introduced, and the 13
    parity fixes before it.
    """
    main_order = orders["main.py"]
    back_order = orders["backtest_runner.py"]

    # Compare only the steps both paths run, preserving main.py's sequence.
    shared = [s for s in main_order if s in set(back_order)]
    index_in_back = {s: i for i, s in enumerate(back_order)}

    undeclared: list[tuple[str, str]] = []
    for i, first in enumerate(shared):
        for second in shared[i + 1 :]:
            if index_in_back[first] > index_in_back[second]:
                pair = frozenset({first, second})
                if pair not in _DECLARED_ORDER_EXEMPTIONS:
                    undeclared.append((first, second))

    assert not undeclared, (
        "the two entry points apply these step pairs in opposite orders without "
        f"declaring why: {undeclared}. Either unify the sequence or add a "
        "_DECLARED_ORDER_EXEMPTIONS entry stating the steps are independent."
    )


def test_declared_exemptions_still_hold(orders: dict[str, list[str]]) -> None:
    """An exemption that no longer describes reality must be removed.

    Otherwise the allowlist silently widens into "anything goes", which is how
    the original divergence went unnoticed.
    """
    main_order = orders["main.py"]
    back_order = orders["backtest_runner.py"]
    shared = {s for s in main_order if s in set(back_order)}

    for pair, reason in _DECLARED_ORDER_EXEMPTIONS.items():
        assert reason.strip(), f"exemption {sorted(pair)} has no justification"
        assert pair <= shared, (
            f"exemption {sorted(pair)} names a step that no longer runs in both paths"
        )
        a, b = sorted(pair)
        inverted = (main_order.index(a) < main_order.index(b)) != (
            back_order.index(a) < back_order.index(b)
        )
        assert inverted, (
            f"exemption {sorted(pair)} is stale: the two paths no longer disagree, "
            "so the entry must be deleted"
        )


def test_main_pipeline_order_matches_main_py(orders: dict[str, list[str]]) -> None:
    """The declared order must be the order main.py actually uses.

    Without this, ``MAIN_PIPELINE_ORDER`` could drift from the file it claims to
    describe -- the same "declared but unread" defect as ``Segments.valid``.
    """
    actual = orders["main.py"]
    declared = [s for s in MAIN_PIPELINE_ORDER if s in set(actual)]
    assert declared == actual, (
        "MAIN_PIPELINE_ORDER disagrees with main.py's actual call order:\n"
        f"  declared: {declared}\n  actual:   {actual}"
    )
