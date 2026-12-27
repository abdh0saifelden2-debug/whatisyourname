"""Fill in realised outcomes for ledger predictions and report accuracy.

Companion to :mod:`operator1.monitoring.prediction_ledger`. The ledger records
what the pipeline predicted; this module waits until a prediction's target date
has passed, fetches the actual close, and writes ``realised`` / ``error`` /
``in_bounds`` / ``direction_correct`` back into the same record.

Run it after the fact:

    python -m operator1.monitoring.score_runs              # score what is due
    python -m operator1.monitoring.score_runs --report     # metrics only

Why a separate module rather than a step in the pipeline: scoring must not
consume API budget or wall-clock time during a run, and a prediction is only
scoreable days after it was made. Keeping it out-of-band also means a broken
price feed can never fail a pipeline run.
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from operator1.logging_setup import setup_logging
from operator1.monitoring import prediction_ledger as pl
from operator1.monitoring.analysis_record import AnalysisRecord

logger = logging.getLogger(__name__)

METRICS_JSON = Path("cache") / "prediction_metrics.json"
METRICS_MD = Path("cache") / "prediction_metrics.md"

# Be gentle with the OHLCV provider: one group per second is plenty and keeps
# a large ledger from tripping rate limits.
_FETCH_SLEEP_S = 1.0

_MAX_SCORE_ATTEMPTS = 3

# Exchange suffix per market, for the yfinance fallback. Markets not listed here
# either need a dedicated client (which the scorer deliberately does not use, to
# stay offline-capable apart from yfinance) or have no suffix.
_TICKER_SUFFIX: dict[str, str] = {
    "jp_jquants": ".T",
    "kr_dart": ".KS",
    "tw_mops": ".TW",
    "br_cvm": ".SA",
    "uk_companies_house": ".L",
    "ca_sedar": ".TO",
    "au_asx": ".AX",
    "hk_hkex": ".HK",
    "cn_sse": ".SS",
    "in_bse": ".NS",
    "sg_sgx": ".SI",
    "sa_tadawul": ".SR",
    "ch_six": ".SW",
    "za_jse": ".JO",
    "mx_bmv": ".MX",
    "ae_dfm": ".AE",
    "fr_esef": ".PA",
    "de_esef": ".DE",
    "nl_esef": ".AS",
    "es_esef": ".MC",
    "it_esef": ".MI",
    "se_esef": ".ST",
    "cl_cmf": ".SN",
}

# Already-qualified tickers must not get a second suffix appended.
_QUALIFIED_SUFFIXES = (
    ".T",
    ".KS",
    ".TW",
    ".SA",
    ".L",
    ".TO",
    ".AX",
    ".HK",
    ".SS",
    ".NS",
    ".SI",
    ".SR",
    ".SW",
    ".JO",
    ".MX",
    ".AE",
    ".PA",
    ".DE",
    ".AS",
    ".MC",
    ".MI",
    ".ST",
    ".SN",
)


def _ticker_for(company: str, market_id: str) -> str:
    """Best-effort ticker for an OHLCV lookup.

    Chilean and other ESEF markets are deliberately left unsuffixed: adding a
    suffix that the free feed does not recognise produces a silent empty result,
    which is worse than a miss we can count.
    """
    name = str(company or "").strip().upper()
    if not name:
        return ""
    if name.endswith(_QUALIFIED_SUFFIXES):
        return name
    suffix = _TICKER_SUFFIX.get(str(market_id or "").strip().lower(), "")
    return f"{name}{suffix}" if suffix else name


# Price-denominated variables, mapped to the OHLCV column that realises them.
# Everything NOT in this map is a fundamental, a ratio or a model score: it has
# its own unit and cannot be checked against a share price. Scoring those against
# Close was the bug -- market_cap (5.696e8) was compared to 35.69 and volume
# (8.114e4) to 35.69, which produced a coverage of 0.035 that described the
# measurement rather than the models.
_PRICE_VARIABLES: dict[str, str] = {
    "close": "close",
    "open": "open",
    "high": "high",
    "low": "low",
    "adjusted_close": "adj close",
}

# Variables whose realised value is derivable from the OHLCV frame alone.
_DERIVED_FROM_PRICE: dict[str, str] = {
    # realised as the close-to-close return over the horizon
    "return_1d": "return",
}


def _fetch_ohlcv(ticker: str, start: str, end: str) -> pd.DataFrame | None:
    """Daily OHLCV in [start, end] with lower-case columns; None if unavailable.

    One download serves every price-denominated variable in the group, which is
    why this returns the whole frame rather than a single series.
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.warning("yfinance not installed; cannot score")
        return None
    try:
        df = yf.download(
            ticker,
            start=start,
            end=end,
            progress=False,
            auto_adjust=False,
        )
    except Exception as exc:
        logger.warning("Fetch failed for %s: %s", ticker, exc)
        return None
    if df is None or getattr(df, "empty", True):
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [str(c[0]) for c in df.columns]
    df.columns = [str(c).strip().lower() for c in df.columns]
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    df.index = idx
    return df.dropna(how="all")


def _fetch_closes(ticker: str, start: str, end: str) -> pd.Series | None:
    """Daily closes in [start, end]; None when unavailable.

    Thin wrapper over :func:`_fetch_ohlcv` for callers that only need closes.
    """
    ohlcv = _fetch_ohlcv(ticker, start, end)
    if ohlcv is None or "close" not in ohlcv.columns:
        return None
    return ohlcv["close"].dropna()


def _realised_series(
    ohlcv: pd.DataFrame | None,
    variable: str,
) -> pd.Series | None:
    """The series whose value at the target date realises *variable*.

    Returns ``None`` when the variable is not price-denominated, which the
    caller must treat as "cannot be scored", never as "scored as zero".
    """
    if ohlcv is None or ohlcv.empty:
        return None
    var = str(variable or "").strip().lower()
    col = _PRICE_VARIABLES.get(var)
    if col is not None and col in ohlcv.columns:
        return ohlcv[col].dropna()
    if _DERIVED_FROM_PRICE.get(var) == "return" and "close" in ohlcv.columns:
        close = ohlcv["close"].dropna()
        return close.pct_change(fill_method=None).dropna()
    return None


def _match_close(series: pd.Series | None, target: str) -> tuple[float | None, str | None]:
    """Close on the first trading day at-or-after *target*.

    Exchanges close for holidays the business-day calendar does not know about,
    so searching forward is more robust than requiring an exact date match.
    """
    if series is None or series.empty or not target:
        return (None, None)
    try:
        ts = pd.Timestamp(target)
    except (TypeError, ValueError):
        return (None, None)

    window = series[series.index >= ts]
    if window.empty:
        return (None, None)
    try:
        return (float(window.iloc[0]), str(window.index[0].date()))
    except (TypeError, ValueError, IndexError):
        return (None, None)


def _direction_correct(record: dict, realised: float | None, baseline: float | None) -> bool | None:
    """Whether the predicted move and the realised move share a sign."""
    if realised is None or baseline is None:
        return None
    try:
        point = float(record.get("point"))
        realised_move = float(realised) - float(baseline)
        predicted_move = point - float(baseline)
    except (TypeError, ValueError):
        return None
    if predicted_move == 0 or realised_move == 0:
        return None
    return (predicted_move > 0) == (realised_move > 0)


def score_due(
    path: Path | str | None = None,
    *,
    as_of: str | None = None,
    max_attempts: int = _MAX_SCORE_ATTEMPTS,
) -> dict[str, int]:
    """Fill outcomes for every record whose target date has passed.

    Groups by ``(market_id, company)`` so one price download serves every
    variable and horizon for that company, then rewrites the ledger once.
    """
    records = pl.read_ledger(path)
    counts = {"due": 0, "scored": 0, "pending": 0, "gave_up": 0, "unscoreable": 0}
    if not records:
        logger.info("Ledger empty — nothing to score")
        return counts

    today = date.fromisoformat(as_of) if as_of else date.today()

    due: list[dict] = []
    gave_up = 0
    for r in records:
        if r.get("realised") is not None:
            continue
        target = r.get("target_date")
        if not target:
            continue
        try:
            if date.fromisoformat(str(target)) > today:
                continue
        except (TypeError, ValueError):
            # INTENTIONAL: a due date that will not parse cannot be compared to today, so the row is
            # not skipped as future-dated.
            continue
        attempts = int(r.get("score_attempts") or 0)
        if attempts >= max_attempts:
            gave_up += 1
            continue
        due.append(r)

    counts["due"] = len(due)
    counts["gave_up"] = gave_up
    if not due:
        logger.info("No unscored predictions are due (gave up on %d)", gave_up)
        return counts

    logger.info("Scoring %d due prediction(s)", len(due))

    # Group so a single fetch covers all variables/horizons for a company.
    groups: dict[tuple[str, str], list[dict]] = {}
    for rec in due:
        key = (str(rec.get("market_id", "")), str(rec.get("company", "")))
        groups.setdefault(key, []).append(rec)

    total_groups = len(groups)
    for i, ((market_id, company), recs) in enumerate(groups.items(), start=1):
        pl._progress("Scoring predictions", i, total_groups, company)

        dates = [r.get("target_date") for r in recs if r.get("target_date")]
        if not dates:
            continue
        # Add a week of slack at the end so a holiday run cannot hide the price.
        earliest = min(dates)
        latest = max(dates)
        end = (pd.Timestamp(latest) + pd.Timedelta(days=7)).strftime("%Y-%m-%d")

        ticker = _ticker_for(company, market_id)
        ohlcv = _fetch_ohlcv(ticker, earliest, end)
        closes = (
            ohlcv["close"].dropna() if (ohlcv is not None and "close" in ohlcv.columns) else None
        )
        now = datetime.now(UTC).isoformat()

        for rec in recs:
            target = rec.get("target_date")

            # Score each variable against ITS OWN realised series. Previously
            # every record in the group was compared with the share Close, so
            # market_cap (5.696e8) was "realised" at 35.69 and volume (8.114e4)
            # at 35.69. That produced a coverage of 0.035 which measured the
            # comparison, not the forecast.
            series = _realised_series(ohlcv, rec.get("variable", ""))
            if series is None:
                # Not price-denominated and no fundamental series is reachable
                # from here, so it cannot be scored. Record why, and do NOT
                # count it as pending -- retrying will never succeed.
                rec["score_skipped_reason"] = (
                    f"no realised series available for {rec.get('variable')!r}: "
                    "only price-denominated variables can be scored from OHLCV"
                )
                rec["last_attempt"] = now
                counts["unscoreable"] = counts.get("unscoreable", 0) + 1
                continue

            realised, matched = _match_close(series, target)

            as_of_ts = rec.get("as_of")
            prior = (
                closes[closes.index <= pd.Timestamp(as_of_ts)]
                if (closes is not None and as_of_ts)
                else None
            )
            baseline = float(prior.iloc[-1]) if (prior is not None and not prior.empty) else None

            if realised is None:
                # Not yet listed (or the feed lags): retry on a later run, but
                # stop eventually so the ledger does not stay "pending" forever.
                rec["score_attempts"] = int(rec.get("score_attempts") or 0) + 1
                rec["last_attempt"] = now
                if rec["score_attempts"] >= max_attempts:
                    counts["gave_up"] += 1
                else:
                    counts["pending"] += 1
                continue

            point = rec.get("point")
            rec["realised"] = realised
            rec["matched_date"] = matched
            rec["scored_at"] = now
            try:
                rec["error"] = float(realised) - float(point)
                rec["abs_pct_error"] = (
                    abs(rec["error"]) / float(point) * 100.0 if float(point) else None
                )
            except (TypeError, ValueError):
                rec["error"] = None
                rec["abs_pct_error"] = None

            lower = rec.get("lower")
            upper = rec.get("upper")
            try:
                rec["in_bounds"] = bool(float(lower) <= float(realised) <= float(upper))
            except (TypeError, ValueError):
                rec["in_bounds"] = None

            rec["direction_correct"] = _direction_correct(rec, realised, baseline)
            counts["scored"] += 1

        if i < total_groups:
            time.sleep(_FETCH_SLEEP_S)

    pl.rewrite_ledger(records, path)
    logger.info("Scored %d record(s); %d still pending", counts["scored"], counts["pending"])
    return counts


class LedgerReportRecord(AnalysisRecord):
    """The scored-ledger accuracy report, with its outputs **declared**.

    This is the port of Qlib's `RecordTemp`/`ACRecordTemp` contract (`workflow/
    record_temp.py:29`, `:219`) onto our JSONL + files workflow. Before it, this
    function wrote three files and declared nothing, so a refactor that dropped one
    write would leave a stale or absent artifact and **nothing would fail** — the same
    "produced but never verified" defect class as F09/F11/F24, in the reporting layer.

    `list()` is the declaration; `AnalysisRecord.generate()` enforces it after saving,
    so declaring an artifact and failing to write it raises `MissingArtifactError`.
    """

    #: Not used: `write_report` writes beside the ledger, which is a caller-chosen
    #: location. Passing an empty artifact_path keeps `directory()` == root.
    artifact_path = None
    depend_cls = None

    HISTORY = "prediction_metrics_history.jsonl"

    def __init__(self, path: Path | str | None = None, **kw) -> None:
        # The caller-facing path is the LEDGER path; artifacts land beside it.
        self.ledger_path = path
        super().__init__(**kw)

    def list(self) -> list[str]:
        """Declare exactly the three artifacts `write_report` has always written."""
        return [METRICS_JSON.name, METRICS_MD.name, self.HISTORY]

    def _generate(self, *args, **kwargs) -> dict[str, object]:
        records = pl.read_ledger(self.ledger_path)
        scored = [r for r in records if r.get("realised") is not None]
        report = pl.summarise(scored)

        self.write_json(METRICS_JSON.name, pl.json_safe(report))
        self.write_text(METRICS_MD.name, pl.render_report_markdown(report))

        # Append to the history so coverage can be tracked across scoring runs. A
        # single number cannot distinguish a real fix from noise; the trend can.
        pl.snapshot(report, self.get_path(self.HISTORY))

        return {
            METRICS_JSON.name: self.get_path(METRICS_JSON.name),
            METRICS_MD.name: self.get_path(METRICS_MD.name),
            self.HISTORY: self.get_path(self.HISTORY),
            # Carried for the caller, not an artifact: `write_report` returns it.
            "_report": report,
        }


def write_report(path: Path | str | None = None) -> dict:
    """Compute metrics from the ledger and write JSON + markdown.

    The metrics files are written *beside the ledger* rather than to a fixed
    ``cache/`` path, so ``--output-dir`` runs keep their artifacts together.
    Writing to a hardcoded directory silently scattered output from runs that
    used a non-default output directory.

    Delegates to :class:`LedgerReportRecord` so the three outputs are **declared and
    verified** rather than written on trust. Signature and return value are unchanged.
    """
    target_dir = Path(path).parent if path else METRICS_JSON.parent
    record = LedgerReportRecord(path=path, root=target_dir)
    artifacts = record.generate()

    report = artifacts.get("_report", {})
    logger.info(
        "Metrics written: %s and %s",
        record.get_path(METRICS_JSON.name),
        record.get_path(METRICS_MD.name),
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score ledger predictions and report accuracy metrics",
    )
    parser.add_argument(
        "--path",
        default=None,
        help="Ledger path (default cache/prediction_ledger.jsonl)",
    )
    parser.add_argument(
        "--as-of",
        default=None,
        help="Treat this ISO date as today",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Report only; do not fetch outcomes",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=_MAX_SCORE_ATTEMPTS,
        help=f"Give up after this many attempts (default: {_MAX_SCORE_ATTEMPTS})",
    )
    args = parser.parse_args(argv)

    setup_logging(style="compact")

    if args.report:
        report = write_report(args.path)
        print(pl.render_report_markdown(report))
        return 0

    counts = score_due(args.path, as_of=args.as_of, max_attempts=args.max_attempts)
    print(
        f"scored={counts['scored']} due={counts['due']} "
        f"pending={counts['pending']} gave_up={counts['gave_up']}"
    )
    report = write_report(args.path)
    print(pl.render_report_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
