from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

FEATURES = [
    "position_code", "price", "form", "season_points", "season_minutes",
    "season_starts", "season_goals", "season_assists", "season_clean_sheets",
    "season_bonus", "season_bps", "season_xg", "season_xa", "season_defcon",
    "is_home", "elite_ownership",
]
POSITION_CODE = {"GK": 1, "GKP": 1, "DEF": 2, "MID": 3, "FWD": 4}
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "fpl_points_model.json"
SOURCE_MAP = {
    "season_points": "total_points", "season_minutes": "minutes", "season_starts": "starts",
    "season_goals": "goals_scored", "season_assists": "assists",
    "season_clean_sheets": "clean_sheets", "season_bonus": "bonus", "season_bps": "bps",
    "season_xg": "expected_goals", "season_xa": "expected_assists",
    "season_defcon": "defensive_contribution",
}


def _number(row: dict[str, Any], *keys: str) -> float:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            try:
                return float(value)
            except (TypeError, ValueError):
                pass
    return 0.0


def live_feature_rows(players: list[dict[str, Any]]) -> list[dict[str, float]]:
    rows = []
    for p in players:
        rows.append({
            "position_code": float(POSITION_CODE.get(p.get("position", ""), 0)),
            "price": _number(p, "price"), "form": _number(p, "form"),
            "season_points": _number(p, "points", "total_points"),
            "season_minutes": _number(p, "minutes"), "season_starts": _number(p, "starts"),
            "season_goals": _number(p, "goals_scored"), "season_assists": _number(p, "assists"),
            "season_clean_sheets": _number(p, "clean_sheets"), "season_bonus": _number(p, "bonus"),
            "season_bps": _number(p, "bps"), "season_xg": _number(p, "xg", "expected_goals"),
            "season_xa": _number(p, "xa", "expected_assists"),
            "season_defcon": _number(p, "defensive_contribution", "defensive_contributions"),
            "is_home": float(bool((p.get("fixture") or [{}])[0].get("home", False))),
            "elite_ownership": _number(p, "elite_ownership"),
        })
    return rows


def _standardize(row: dict[str, float], means: dict[str, float], scales: dict[str, float]) -> list[float]:
    return [1.0] + [(row.get(name, 0.0) - means.get(name, 0.0)) / scales.get(name, 1.0) for name in FEATURES]


def _predict(row: dict[str, float], bundle: dict[str, Any]) -> float:
    vector = _standardize(row, bundle["means"], bundle["scales"])
    return sum(weight * value for weight, value in zip(bundle["weights"], vector))


def load_model() -> dict[str, Any] | None:
    if not MODEL_PATH.exists():
        return None
    try:
        return json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return None


def score_live_players(players: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    bundle = load_model()
    if bundle is None:
        return [{**player, "expected_points": _number(player, "form")} for player in players], {
            "status": "baseline_preview", "label": "FORM BASELINE", "mae": None,
        }
    features = live_feature_rows(players)
    metrics = bundle.get("metrics", {})
    beats_baseline = metrics.get("mae", float("inf")) < metrics.get("baseline_mae", float("inf"))
    scored = []
    for player, row in zip(players, features):
        model_points = round(_predict(row, bundle), 2)
        scored.append({
            **player, "ml_expected_points": model_points,
            "expected_points": model_points if beats_baseline else _number(player, "form"),
        })
    return scored, {
        "status": "ml_active" if beats_baseline else "ml_experimental",
        "label": "ML MODEL" if beats_baseline else "ML EXPERIMENT",
        "mae": metrics.get("mae"),
        "baseline_mae": metrics.get("baseline_mae"), "trained_through": bundle.get("trained_through"),
    }


def training_rows(files: list[Path]) -> list[dict[str, Any]]:
    by_player: dict[tuple[str, int], list[dict[str, str]]] = defaultdict(list)
    for path in files:
        season = path.parent.parent.name
        try:
            with path.open("r", newline="", encoding="utf-8-sig") as handle:
                for row in csv.DictReader(handle):
                    try:
                        element = int(float(row.get("element", "")))
                        round_number = int(float(row.get("round", "")))
                    except (TypeError, ValueError):
                        continue
                    row["_round"] = str(round_number)
                    by_player[(season, element)].append(row)
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
    if not by_player:
        raise ValueError("No usable historical gameweek CSV files were found.")

    samples = []
    for (season, _element), history in by_player.items():
        history.sort(key=lambda row: int(row["_round"]))
        cumulative = {feature: 0.0 for feature in SOURCE_MAP}
        recent_points: list[float] = []
        for row in history:
            position = row.get("position", "")
            try:
                target = float(row.get("total_points") or 0)
            except (TypeError, ValueError):
                target = 0.0
            try:
                price = float(row.get("value") or 0) / 10
            except (TypeError, ValueError):
                price = 0.0
            values = {name: cumulative[name] for name in SOURCE_MAP}
            values.update({
                "position_code": float(POSITION_CODE.get(position, 0)), "price": price,
                "form": sum(recent_points[-3:]) / max(1, len(recent_points[-3:])),
                "is_home": 1.0 if row.get("was_home", "").lower() == "true" else 0.0,
                "elite_ownership": 0.0,
            })
            samples.append({"season": season, "round": int(row["_round"]), "features": values, "target": target})
            recent_points.append(target)
            for feature, source in SOURCE_MAP.items():
                try:
                    cumulative[feature] += float(row.get(source) or 0)
                except (TypeError, ValueError):
                    pass
    return samples


def _fit_linear(samples: list[dict[str, Any]], ridge: float = 3.0) -> dict[str, Any]:
    count = len(samples)
    means = {name: sum(sample["features"][name] for sample in samples) / count for name in FEATURES}
    scales = {}
    for name in FEATURES:
        variance = sum((sample["features"][name] - means[name]) ** 2 for sample in samples) / count
        scales[name] = math.sqrt(variance) or 1.0

    size = len(FEATURES) + 1
    gram = [[0.0] * size for _ in range(size)]
    target_sum = [0.0] * size
    for sample in samples:
        vector = _standardize(sample["features"], means, scales)
        target = sample["target"]
        weight = sample.get("weight", 1.0)
        for i, value in enumerate(vector):
            target_sum[i] += weight * value * target
            for j in range(i, size):
                gram[i][j] += weight * value * vector[j]
    for i in range(size):
        for j in range(i):
            gram[i][j] = gram[j][i]
        if i:
            gram[i][i] += ridge
    weights = _solve(gram, target_sum)
    return {"weights": weights, "means": means, "scales": scales}


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Solve a small dense system with pivoted Gaussian elimination."""
    augmented = [row[:] + [value] for row, value in zip(matrix, vector)]
    size = len(vector)
    for col in range(size):
        pivot = max(range(col, size), key=lambda row: abs(augmented[row][col]))
        if abs(augmented[pivot][col]) < 1e-12:
            continue
        augmented[col], augmented[pivot] = augmented[pivot], augmented[col]
        divisor = augmented[col][col]
        augmented[col] = [value / divisor for value in augmented[col]]
        for row in range(size):
            if row == col:
                continue
            factor = augmented[row][col]
            if factor:
                augmented[row] = [a - factor * b for a, b in zip(augmented[row], augmented[col])]
    return [augmented[i][-1] for i in range(size)]


def train_from_directory(data_dir: Path) -> dict[str, Any]:
    samples = training_rows(sorted(data_dir.rglob("gw*.csv")))
    seasons = sorted({sample["season"] for sample in samples})
    if len(seasons) < 2:
        raise ValueError("At least two historical seasons are needed for an unseen-season validation.")
    validation_season = seasons[-1]
    train = [sample for sample in samples if sample["season"] != validation_season]
    valid = [sample for sample in samples if sample["season"] == validation_season]
    if not train or not valid:
        raise ValueError("Could not create a chronological train/validation split.")
    validation_model = _fit_linear(train)
    model_mae = sum(abs(sample["target"] - _predict(sample["features"], validation_model)) for sample in valid) / len(valid)
    baseline_mae = sum(abs(sample["target"] - sample["features"]["form"]) for sample in valid) / len(valid)
    model = _fit_linear(samples)
    last_round = max(sample["round"] for sample in samples if sample["season"] == seasons[-1])
    bundle = {
        **model, "features": FEATURES, "trained_through": f"{seasons[-1]} GW{last_round}", "seasons": seasons,
        "metrics": {"mae": round(model_mae, 3), "baseline_mae": round(baseline_mae, 3),
                    "validation_season": validation_season, "validation_rows": len(valid), "training_rows": len(samples)},
    }
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_PATH.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    metrics_path = MODEL_PATH.parent / "metrics.json"
    metrics_path.write_text(json.dumps(bundle["metrics"] | {"seasons": seasons}, indent=2), encoding="utf-8")
    return bundle
