from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE = "https://fantasy.premierleague.com/api"
TTL = timedelta(minutes=15)
_cache: tuple[datetime, dict[str, Any]] | None = None


class FPLDataError(RuntimeError):
    pass


class FPLUnavailableError(FPLDataError):
    """Temporary upstream outage; retry later instead of changing the entry ID."""


def _get_json(url: str) -> Any:
    try:
        with requests.Session() as session:
            retry = Retry(total=2, backoff_factor=0.5, status_forcelist=(429, 500, 502, 503, 504), allowed_methods={"GET"}, raise_on_status=False)
            session.mount("https://", HTTPAdapter(max_retries=retry))
            response = session.get(url, timeout=15, headers={"User-Agent": "Ballon-d-orgu/0.2", "Accept": "application/json"})
        if response.status_code == 503 and "the game is being updated" in response.text.lower():
            raise FPLUnavailableError("FPL is updating the game after the deadline. Team imports and recommendations will be available when FPL finishes. Please try again shortly.")
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        logging.getLogger(__name__).warning("FPL upstream failure: %s status=%s type=%s", url.removeprefix(BASE), status, type(exc).__name__)
        if status in {429, 500, 502, 503, 504} or isinstance(exc, requests.Timeout):
            raise FPLUnavailableError("FPL is temporarily unavailable. Please try your team import again shortly.") from exc
        raise FPLDataError("Live FPL data is unavailable right now. Please try again shortly.") from exc


def get_live_players() -> dict[str, Any]:
    global _cache
    now = datetime.now(timezone.utc)
    if _cache and now - _cache[0] < TTL:
        return _cache[1]

    bootstrap = _get_json(f"{BASE}/bootstrap-static/")
    fixtures = _get_json(f"{BASE}/fixtures/")
    teams = {team["id"]: team for team in bootstrap.get("teams", [])}
    positions = {
        kind["id"]: ("GK" if kind.get("singular_name_short") == "GKP" else kind.get("singular_name_short", "—"))
        for kind in bootstrap.get("element_types", [])
    }
    events = bootstrap.get("events", [])
    upcoming = next((event for event in events if event.get("is_next")), None)
    if not upcoming:
        upcoming = next((event for event in events if event.get("is_current")), None)
    event_id = upcoming.get("id") if upcoming else None
    future_events = [event for event in events if event_id and event.get("id", 0) >= event_id][:5]
    future_ids = {event["id"] for event in future_events}
    fixture_by_team_event: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for fixture in fixtures:
        if fixture.get("event") not in future_ids:
            continue
        home = teams.get(fixture.get("team_h"), {})
        away = teams.get(fixture.get("team_a"), {})
        fixture_by_team_event.setdefault((fixture.get("team_h"), fixture.get("event")), []).append({
            "opponent": away.get("short_name", "TBD"), "home": True,
            "difficulty": fixture.get("team_h_difficulty"), "fixture_id": fixture.get("id"),
        })
        fixture_by_team_event.setdefault((fixture.get("team_a"), fixture.get("event")), []).append({
            "opponent": home.get("short_name", "TBD"), "home": False,
            "difficulty": fixture.get("team_a_difficulty"), "fixture_id": fixture.get("id"),
        })

    rows = []
    for p in bootstrap.get("elements", []):
        team = teams.get(p.get("team"), {})
        player_fixtures = {
            str(event["id"]): fixture_by_team_event.get((p.get("team"), event["id"]), [])
            for event in future_events
        }
        next_fixtures = player_fixtures.get(str(event_id), [])
        rows.append({
            "id": p["id"], "name": p.get("web_name", "Unknown"),
            "full_name": f"{p.get('first_name', '')} {p.get('second_name', '')}".strip(),
            "team_id": team.get("id"),
            "crest_url": f"https://resources.premierleague.com/premierleague/badges/50/t{team.get('code')}@x2.png" if team.get("code") else None,
            "team": team.get("short_name", "—"), "team_name": team.get("name", "Unknown"),
            "position": positions.get(p.get("element_type"), "—"),
            "price": p.get("now_cost", 0) / 10,
            "price_tenths": p.get("now_cost", 0),
            "points": p.get("total_points", 0), "form": float(p.get("form") or 0),
            "points_per_game": float(p.get("points_per_game") or 0),
            "minutes": p.get("minutes", 0), "starts": p.get("starts", 0),
            "status": p.get("status", "a"), "news": p.get("news", ""),
            "goals_scored": p.get("goals_scored", 0), "assists": p.get("assists", 0),
            "clean_sheets": p.get("clean_sheets", 0), "bonus": p.get("bonus", 0),
            "bps": p.get("bps", 0),
            "xg": float(p.get("expected_goals") or 0),
            "xa": float(p.get("expected_assists") or 0),
            "defensive_contribution": p.get("defensive_contribution", 0),
            "fixture": next_fixtures, "fixtures_by_gameweek": player_fixtures,
        })
    from fpl_ai.model import score_live_players
    from fpl_ai.elite import attach_elite_signals
    elite_status = attach_elite_signals(rows)
    rows, model_status = score_live_players(rows)
    from fpl_ai.optimizer import project_players
    rows = project_players(rows, future_events, model_status)
    payload = {
        "players": rows,
        "gameweek": {"id": event_id, "name": upcoming.get("name") if upcoming else "—",
                      "deadline": upcoming.get("deadline_time") if upcoming else None},
        "horizon_gameweeks": [{"id": event["id"], "name": event.get("name"), "deadline": event.get("deadline_time")}
                              for event in future_events],
        "updated_at": now.isoformat(),
        "forecast_status": model_status,
        "elite_status": elite_status,
    }
    _cache = (now, payload)
    return payload
