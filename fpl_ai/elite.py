"""Collect public top-100 squads. Offline collection never blocks a live request."""
from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from fpl_ai.data import BASE, FPLDataError, _get_json

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "data" / "cache" / "elite.json"
SNAPSHOT_PATH = ROOT / "models" / "elite_snapshot.json"


def save_deployment_snapshot(bundle):
    """Ship aggregate ownership with the model; keep raw manager histories local."""
    latest = str(bundle["events"][-1])
    snapshot = {"collected_at": bundle["collected_at"], "events": [int(latest)],
                "snapshots": {latest: bundle["snapshots"][latest]}}
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")


def attach_elite_signals(players):
    bundle = None
    for path in (PATH, SNAPSHOT_PATH):
        try:
            bundle = json.loads(path.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            continue
    if bundle is None:
        return {"available": False, "managers": 0}
    latest = str(bundle["events"][-1])
    snapshot = bundle["snapshots"][latest]
    age = datetime.now(timezone.utc) - datetime.fromisoformat(bundle["collected_at"])
    for player in players:
        player["elite_ownership"] = round(100 * snapshot["counts"].get(str(player["id"]), 0) / max(1, snapshot["managers"]), 1)
    return {"available": True, "managers": snapshot["managers"], "gameweek": int(latest),
            "collected_at": bundle["collected_at"], "stale": age.total_seconds() > 86400}


def collect():
    bootstrap = _get_json(f"{BASE}/bootstrap-static/")
    completed = [e["id"] for e in bootstrap["events"] if e.get("finished") and e.get("data_checked")]
    if not completed:
        raise FPLDataError("No completed gameweek is available for training.")
    events = completed[-4:]
    standings = []
    page = 1
    while len(standings) < 100:
        payload = _get_json(f"{BASE}/leagues-classic/314/standings/?page_standings={page}")
        standings.extend(payload["standings"]["results"])
        if not payload["standings"].get("has_next"):
            break
        page += 1
    managers = sorted({m["entry"]: m for m in standings}.values(), key=lambda m: m["rank"])[:100]
    if len(managers) < 100:
        raise FPLDataError(f"Only {len(managers)} top managers found; expected 100.")
    snapshots = {str(gw): {"counts": Counter(), "managers": 0} for gw in events}
    failures = []
    def fetch(job):
        entry, gw = job
        return gw, _get_json(f"{BASE}/entry/{entry}/event/{gw}/picks/")
    jobs = [(m["entry"], gw) for m in managers for gw in events]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(fetch, job): job for job in jobs}
        for index, future in enumerate(as_completed(futures), 1):
            try:
                gw, picks = future.result()
                ids = {p["element"] for p in picks.get("picks", [])}
                if len(ids) != 15:
                    raise ValueError("Incomplete picks")
                snapshots[str(gw)]["counts"].update(ids)
                snapshots[str(gw)]["managers"] += 1
            except (FPLDataError, ValueError) as exc:
                failures.append({"job": futures[future], "error": str(exc)})
            if index % 50 == 0:
                print(f"Squad snapshots: {index}/{len(jobs)}", flush=True)
    if any(s["managers"] < 90 for s in snapshots.values()):
        raise FPLDataError("Too many missing manager squads to train reliably; existing model retained.")
    ids = sorted({int(element) for s in snapshots.values() for element in s["counts"]})
    histories = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_get_json, f"{BASE}/element-summary/{element}/"): element for element in ids}
        for future in as_completed(futures):
            element = futures[future]
            try:
                histories[str(element)] = future.result()["history"]
            except FPLDataError:
                failures.append({"player": element})
    bundle = {"collected_at": datetime.now(timezone.utc).isoformat(), "events": events,
              "managers": [{"entry": m["entry"], "rank": m["rank"]} for m in managers],
              "snapshots": snapshots, "histories": histories,
              "elements": bootstrap["elements"], "failures": failures,
              "cohort_caveat": "Current top-100 cohort selected retrospectively. Historical results have selection bias; not a prospective performance claim."}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(bundle), encoding="utf-8")
    print(f"Collected {len(managers)} managers, {len(histories)} player histories, GW{events[0]}–{events[-1]}; {len(failures)} failures.", flush=True)
    return bundle


def training_samples(bundle):
    from fpl_ai.model import SOURCE_MAP
    elements = {p["id"]: p for p in bundle["elements"]}
    samples = []
    for key, history in bundle["histories"].items():
        element = elements[int(key)]
        cumulative = {feature: 0.0 for feature in SOURCE_MAP}
        recent = []
        grouped = {}
        for row in history:
            grouped.setdefault(row["round"], []).append(row)
        for gw, rows in sorted(grouped.items()):
            snapshot = bundle["snapshots"].get(str(gw))
            if snapshot:
                ownership = 100 * snapshot["counts"].get(key, 0) / snapshot["managers"]
                features = {**cumulative, "position_code": float(element["element_type"]),
                            "price": rows[0]["value"] / 10, "form": sum(recent[-3:]) / max(1, len(recent[-3:])),
                            "is_home": float(rows[0]["was_home"]), "elite_ownership": ownership}
                samples.append({"season": "current", "round": gw, "features": features,
                                "target": sum(r["total_points"] for r in rows), "weight": 1 + ownership / 25})
            recent.append(sum(r["total_points"] for r in rows))
            for feature, source in SOURCE_MAP.items():
                cumulative[feature] += sum(float(r.get(source) or 0) for r in rows)
    return samples
