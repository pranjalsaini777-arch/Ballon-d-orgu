"""Refresh the top-100 cohort and retrain with a chronological current-season holdout."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fpl_ai.elite import collect, training_samples, save_deployment_snapshot
from fpl_ai.model import MODEL_PATH, FEATURES, _fit_linear, _predict, training_rows

if __name__ == "__main__":
    cohort = collect()
    historical = training_rows(sorted((ROOT / "data" / "historical").rglob("gw*.csv")))
    current = training_samples(cohort)
    last_gw = max(s["round"] for s in current)
    train = historical + [s for s in current if s["round"] < last_gw]
    valid = [s for s in current if s["round"] == last_gw]
    if len(valid) < 30:
        raise ValueError("Insufficient current-season validation rows; original model retained.")
    candidate = _fit_linear(train)
    mae = sum(abs(s["target"] - _predict(s["features"], candidate)) for s in valid) / len(valid)
    baseline = sum(abs(s["target"] - s["features"]["form"]) for s in valid) / len(valid)
    metrics = {"mae": round(mae, 3), "baseline_mae": round(baseline, 3),
               "validation_season": "current", "validation_gameweek": last_gw,
               "validation_rows": len(valid), "training_rows": len(train),
               "elite_rows": len(current), "top_managers": len(cohort["managers"]),
               "cohort_caveat": cohort["cohort_caveat"], "collected_at": cohort["collected_at"]}
    # The held-out GW is used only for evaluation, then included in the next-GW fit.
    fitted = _fit_linear(historical + current)
    bundle = {**fitted, "features": FEATURES, "metrics": metrics,
              "trained_through": f"Current season GW{last_gw}", "seasons": sorted({s["season"] for s in historical})}
    MODEL_PATH.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    (MODEL_PATH.parent / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    save_deployment_snapshot(cohort)
    print(json.dumps(metrics, indent=2), flush=True)
