"""Read-only catalog of completed offline experiments; no trading or training hooks."""
import hashlib
import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[2] / "research_lab" / "results"
STUDIES = (
    ("wave2-2026", "Wave 2 · Expected net return", "expected-net-r-wave2-v1"),
    ("pilot-2025", "Pilot · Trade outcome classification", "candidate-outcomes-v1-fixed30m"),
)


def _reject_constant(value):
    raise ValueError("Non-finite report number")


def _load(path):
    with path.open("rb") as f:
        raw = f.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("Report too large")
    return raw, json.loads(raw, parse_constant=_reject_constant)


def catalog(directory=None):
    directory = Path(directory) if directory is not None else RESULTS
    runs, unavailable = [], []
    for stem, title, version in STUDIES:
        try:
            raw, manifest = _load(directory / (stem + "-manifest.json"))
            report_raw, report = _load(directory / (stem + "-report.json"))
            digest = hashlib.sha256(raw).hexdigest()
            if (manifest["source"] != "binance_usdm_futures_official_archive"
                    or report["source_manifest_sha256"] != digest
                    or report["version"] != version
                    or report["approved_for_trading"] is not False
                    or report["selected"] is not None):
                raise ValueError("Unexpected source, version or research approval")
            symbols = manifest["requested_symbols"]
            months = manifest["requested_months"]
            records = manifest["records"]
            if ({(r["symbol"], r["month"]) for r in records}
                    != {(s, m) for s in symbols for m in months}
                    or len(records) != len(symbols) * len(months)):
                raise ValueError("Incomplete source manifest")
            experiments = report["experiments"]
            baseline = report["v2_baseline_holdout"] if stem == "wave2-2026" else report["holdout_baseline"]
            if not experiments or baseline["trades"] <= 0:
                raise ValueError("Incomplete report")
            runs.append({
                "id": stem, "title": title, "source": manifest["source"],
                "symbols": symbols, "months": months, "interval_seconds": manifest["interval_seconds"],
                "archive_count": len(records), "candles": sum(r["rows"] for r in records),
                "missing_bars": sum(r["missing_bars"] for r in records),
                "manifest_sha256": digest, "report_sha256": hashlib.sha256(report_raw).hexdigest(),
                "report": report,
            })
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            unavailable.append({"id": stem, "title": title, "reason": "Report missing or failed integrity checks"})
    return {"execution": "research_only", "training_location": "offline",
            "model_order_authority": False, "runs": runs, "unavailable": unavailable}
