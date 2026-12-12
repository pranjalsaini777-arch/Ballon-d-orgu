from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fpl_ai.data import FPLDataError, FPLUnavailableError, get_live_players
from fpl_ai.model import load_model
from fpl_ai.team import load_team, recommendations

ROOT = Path(__file__).parent
app = FastAPI(title="Ballon d'orgu", version="0.2.0")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
@app.get("/team")
@app.get("/players")
def home() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    bundle = load_model()
    metrics = (bundle or {}).get("metrics", {})
    active = metrics.get("mae", float("inf")) < metrics.get("baseline_mae", float("inf"))
    return {"status": "ok", "forecast_status": ("ml_active" if active else "ml_experimental") if bundle else "baseline_preview"}


@app.get("/api/players")
def players() -> dict:
    try:
        return get_live_players()
    except FPLDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/team/{entry_id}")
def team(entry_id: int) -> dict:
    try:
        return load_team(entry_id, get_live_players())
    except FPLUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "60"}) from exc
    except FPLDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/team/{entry_id}/recommendations")
def team_recommendations(entry_id: int, chip: str = Query(default="none")) -> dict:
    try:
        return recommendations(entry_id, get_live_players(), chip)
    except FPLUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "60"}) from exc
    except FPLDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
