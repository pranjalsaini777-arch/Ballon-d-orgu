from __future__ import annotations

from collections import Counter
from typing import Any

FORMATIONS = [(3, 4, 3), (3, 5, 2), (4, 3, 3), (4, 4, 2), (4, 5, 1),
              (5, 2, 3), (5, 3, 2), (5, 4, 1)]
CHIP_ALIASES = {"3xc": "triple_captain", "bboost": "bench_boost", "freehit": "free_hit"}
CHIP_LABELS = {"wildcard": "Wildcard", "free_hit": "Free Hit", "bench_boost": "Bench Boost", "triple_captain": "Triple Captain"}


def normalize_chip(value: str | None) -> str | None:
    if not value:
        return None
    name = value.lower().replace(" ", "_")
    return CHIP_ALIASES.get(name, name)


def project_players(players: list[dict[str, Any]], events: list[dict[str, Any]], model_status: dict[str, Any]) -> list[dict[str, Any]]:
    use_model = model_status.get("status") == "ml_active"
    for player in players:
        status = player.get("status", "a")
        availability = 0.0 if status in {"i", "s", "u"} else 0.55 if status == "d" else 0.97
        recent = float(player.get("ml_expected_points", player.get("form", 0))) if use_model else float(player.get("form", 0))
        season_rate = float(player.get("points_per_game", 0))
        gameweek_points = {}
        for index, event in enumerate(events):
            gw = str(event["id"])
            fixtures = player.get("fixtures_by_gameweek", {}).get(gw, [])
            trend_weight = 1.0 if index == 0 else max(0.4, 0.82 ** index)
            base = trend_weight * recent + (1 - trend_weight) * season_rate
            event_points = 0.0
            for fixture in fixtures:
                difficulty = float(fixture.get("difficulty") or 3)
                difficulty_factor = min(1.12, max(0.82, 1 + (3 - difficulty) * 0.06))
                event_points += max(-0.5, base) * difficulty_factor * availability
            gameweek_points[gw] = round(event_points, 2)
        player["gameweek_points"] = gameweek_points
        player["next_expected_points"] = gameweek_points.get(str(events[0]["id"]), 0) if events else 0
        player["horizon_expected_points"] = round(sum(gameweek_points.values()), 2)
        player["play_probability"] = availability
        player["projection_basis"] = "ml" if use_model else "recent_form"
    return players


def _value(player: dict[str, Any], gw_id: int) -> float:
    return float(player.get("gameweek_points", {}).get(str(gw_id), 0) or 0)


def best_lineup(squad: list[dict[str, Any]], gw_id: int, multiplier: int = 2) -> dict[str, Any]:
    by_position = {pos: [p for p in squad if p.get("position") == pos] for pos in ("GK", "DEF", "MID", "FWD")}
    if len(by_position["GK"]) < 1 or len(by_position["DEF"]) < 3 or len(by_position["MID"]) < 2 or len(by_position["FWD"]) < 1:
        raise ValueError("Squad cannot form a legal FPL starting XI.")
    keeper = max(by_position["GK"], key=lambda p: _value(p, gw_id))
    ranked = {pos: sorted(by_position[pos], key=lambda p: _value(p, gw_id), reverse=True) for pos in ("DEF", "MID", "FWD")}
    best = None
    for defenders, midfielders, forwards in FORMATIONS:
        if len(ranked["DEF"]) < defenders or len(ranked["MID"]) < midfielders or len(ranked["FWD"]) < forwards:
            continue
        starters = [keeper] + ranked["DEF"][:defenders] + ranked["MID"][:midfielders] + ranked["FWD"][:forwards]
        captain = max(starters, key=lambda p: _value(p, gw_id))
        base = sum(_value(p, gw_id) for p in starters)
        total = base + (multiplier - 1) * _value(captain, gw_id)
        if best is None or total > best["total"]:
            selected = {p["id"] for p in starters}
            bench_gk = sorted([p for p in by_position["GK"] if p["id"] not in selected], key=lambda p: _value(p, gw_id), reverse=True)
            bench_outfield = sorted([p for p in squad if p["position"] != "GK" and p["id"] not in selected], key=lambda p: _value(p, gw_id), reverse=True)
            bench = bench_gk + bench_outfield
            best = {
                "starters": starters, "bench": bench, "captain": captain,
                "formation": f"{defenders}-{midfielders}-{forwards}",
                "starting_points": round(base, 2), "captain_points": round(_value(captain, gw_id), 2),
                "total": round(total, 2),
            }
    if best is None:
        raise ValueError("No legal starting formation is possible for this squad.")
    return best


def _horizon_score(squad: list[dict[str, Any]], event_ids: list[int], chip: str | None = None) -> float:
    total = 0.0
    for gw_id in event_ids:
        lineup = best_lineup(squad, gw_id, multiplier=3 if chip == "triple_captain" and gw_id == event_ids[0] else 2)
        total += lineup["total"]
        if chip == "bench_boost" and gw_id == event_ids[0]:
            total += sum(_value(player, gw_id) for player in lineup["bench"])
    return total


def _club_legal(squad: list[dict[str, Any]]) -> bool:
    return max(Counter(p.get("team") for p in squad).values(), default=0) <= 3


def _sale_price(player: dict[str, Any]) -> int:
    if player.get("selling_price_tenths") is not None:
        return int(player["selling_price_tenths"])
    current = int(player.get("price_tenths", round(float(player.get("price", 0)) * 10)))
    purchase = int(player.get("purchase_price_tenths", current))
    return purchase + (current - purchase) // 2 if current > purchase else current


def optimize_transfers(
    squad: list[dict[str, Any]], players: list[dict[str, Any]], bank_tenths: int,
    free_transfers: int, existing_transfers: int, event_ids: list[int], chip: str | None = None,
    allow_hits: bool = False,
) -> dict[str, Any]:
    if len(squad) != 15:
        raise ValueError("FPL requires a complete 15-player squad before transfer optimization.")
    if chip not in {None, "wildcard", "free_hit", "bench_boost", "triple_captain"}:
        chip = None
    if chip == "free_hit":
        score_events = event_ids[:1]
        max_moves = 15
    else:
        score_events = event_ids
        max_moves = 15 if chip == "wildcard" else (max(0, 20 - existing_transfers) if allow_hits else max(0, free_transfers - existing_transfers))

    current = [dict(player) for player in squad]
    scoring_chip = chip if chip in {"bench_boost", "triple_captain"} else None
    original_score = _horizon_score(current, score_events, scoring_chip)
    current_score = original_score
    bank = int(bank_tenths)
    moves = []
    if chip in {"wildcard", "free_hit"}:
        hit_before = 0
    else:
        hit_before = max(0, existing_transfers - free_transfers) * 4

    position_pool: dict[str, list[dict[str, Any]]] = {}
    for position in ("GK", "DEF", "MID", "FWD"):
        candidates = [p for p in players if p.get("position") == position]
        candidates.sort(key=lambda p: sum(_value(p, gw) for gw in score_events), reverse=True)
        position_pool[position] = candidates[:28]

    for _ in range(max_moves):
        owned = {p["id"] for p in current}
        already_bought = {move["in"]["id"] for move in moves}
        already_sold = {move["out"]["id"] for move in moves}
        best_move = None
        next_transfer_count = existing_transfers + len(moves) + 1
        hit_after = 0 if chip in {"wildcard", "free_hit"} else max(0, next_transfer_count - free_transfers) * 4
        incremental_hit = hit_after - hit_before
        for outgoing in current:
            if outgoing["id"] in already_bought:
                continue
            for incoming in position_pool.get(outgoing.get("position"), []):
                if incoming["id"] in owned or incoming["id"] in already_sold:
                    continue
                new_bank = bank + _sale_price(outgoing) - int(incoming.get("price_tenths", round(float(incoming.get("price", 0)) * 10)))
                if new_bank < 0:
                    continue
                replacement = dict(incoming)
                buy_cost = int(incoming.get("price_tenths", round(float(incoming.get("price", 0)) * 10)))
                replacement["purchase_price_tenths"] = buy_cost
                replacement["selling_price_tenths"] = buy_cost
                candidate_squad = [replacement if p["id"] == outgoing["id"] else p for p in current]
                if not _club_legal(candidate_squad):
                    continue
                new_score = _horizon_score(candidate_squad, score_events, scoring_chip)
                net_gain = new_score - current_score - incremental_hit
                if best_move is None or net_gain > best_move["net_gain"]:
                    best_move = {
                        "out": outgoing, "in": replacement, "bank": new_bank,
                        "score": new_score, "net_gain": net_gain,
                        "hit": incremental_hit,
                    }
        if best_move is None or best_move["net_gain"] <= 0.01:
            break
        current = [best_move["in"] if p["id"] == best_move["out"]["id"] else p for p in current]
        bank = best_move["bank"]
        current_score = best_move["score"]
        hit_before += best_move["hit"]
        moves.append({
            "out": _public_player(best_move["out"]), "in": _public_player(best_move["in"]),
            "sell_price": round(_sale_price(best_move["out"]) / 10, 1),
            "buy_price": round(int(best_move["in"].get("price_tenths", 0)) / 10, 1),
            "net_gain": round(best_move["net_gain"], 2), "hit_cost": best_move["hit"],
            "priority": len(moves) + 1, "bank_after_tenths": bank,
            "reason": f"Estimated {best_move['net_gain']:.1f} extra points over {len(score_events)} gameweeks after this move's hit. Incoming form {float(best_move['in'].get('form', 0)):.1f}; outgoing form {float(best_move['out'].get('form', 0)):.1f}.",
        })

    lineups = []
    for gw_id in score_events:
        lineup = best_lineup(current, gw_id, multiplier=3 if chip == "triple_captain" and gw_id == score_events[0] else 2)
        lineup_points = lineup["total"]
        if chip == "bench_boost" and gw_id == score_events[0]:
            lineup_points += sum(_value(player, gw_id) for player in lineup["bench"])
        lineups.append({
            "gameweek": gw_id, "formation": lineup["formation"],
            "starters": [_public_player(p) | {"expected_points": _value(p, gw_id)} for p in lineup["starters"]],
            "bench": [_public_player(p) | {"expected_points": _value(p, gw_id)} for p in lineup["bench"]],
            "captain": _public_player(lineup["captain"]),
            "vice_captain": _public_player(max((p for p in lineup["starters"] if p["id"] != lineup["captain"]["id"]), key=lambda p: _value(p, gw_id))),
            "expected_points": round(lineup_points, 2),
        })
    transfer_hit = sum(move["hit_cost"] for move in moves)
    return {
        "chip": chip or "none", "transfers": moves,
        "free_transfers": free_transfers, "transfer_count": existing_transfers + len(moves),
        "hit_cost": transfer_hit, "bank_after_tenths": bank,
        "baseline_expected_points": round(original_score, 2),
        "expected_points_after": round(current_score, 2),
        "net_gain": round(current_score - original_score - transfer_hit, 2),
        "lineups": lineups,
    }


def _public_player(player: dict[str, Any]) -> dict[str, Any]:
    return {key: player.get(key) for key in ("id", "name", "full_name", "team", "team_id", "team_name", "crest_url", "position", "price", "status", "news", "fixture", "form", "points", "next_expected_points", "elite_ownership")}


def analyze_chips(
    squad: list[dict[str, Any]], players: list[dict[str, Any]], bank_tenths: int,
    free_transfers: int, existing_transfers: int, event_ids: list[int], chip_state: dict[str, bool], active_chip: str | None = None,
) -> dict[str, Any]:
    first_gw = event_ids[0]
    current_lineup = best_lineup(squad, first_gw)
    chip_options = []
    values: dict[str, float] = {}

    if chip_state.get("wildcard"):
        wildcard = optimize_transfers(squad, players, bank_tenths, free_transfers, existing_transfers, event_ids, "wildcard")
        values["wildcard"] = max(0, wildcard["expected_points_after"] - wildcard["baseline_expected_points"])
        chip_options.append({"chip": "wildcard", "label": "Wildcard", "available": True,
                             "estimated_gain": round(values["wildcard"], 2),
                             "reason": "Permanent rebuild; compares the best five-gameweek plan with your current squad.",
                             "transfers": wildcard["transfers"]})
    else:
        chip_options.append({"chip": "wildcard", "label": "Wildcard", "available": False, "estimated_gain": None, "reason": "No Wildcard available for this season period."})

    if chip_state.get("free_hit"):
        freehit = optimize_transfers(squad, players, bank_tenths, free_transfers, existing_transfers, event_ids[:1], "free_hit")
        values["free_hit"] = max(0, freehit["expected_points_after"] - freehit["baseline_expected_points"])
        chip_options.append({"chip": "free_hit", "label": "Free Hit", "available": True,
                             "estimated_gain": round(values["free_hit"], 2),
                             "reason": "Temporary one-gameweek squad; your original squad returns next deadline.",
                             "transfers": freehit["transfers"]})
    else:
        chip_options.append({"chip": "free_hit", "label": "Free Hit", "available": False, "estimated_gain": None, "reason": "No Free Hit available, or it cannot be used in consecutive gameweeks."})

    bench_score = sum(_value(p, first_gw) for p in current_lineup["bench"])
    values["bench_boost"] = max(0, bench_score)
    chip_options.append({"chip": "bench_boost", "label": "Bench Boost", "available": bool(chip_state.get("bench_boost")),
                         "estimated_gain": round(values["bench_boost"], 2) if chip_state.get("bench_boost") else None,
                         "reason": f"Adds the four bench projections this gameweek ({bench_score:.1f} projected points)."})

    tc_gain = current_lineup["captain_points"]
    values["triple_captain"] = max(0, tc_gain)
    chip_options.append({"chip": "triple_captain", "label": "Triple Captain", "available": bool(chip_state.get("triple_captain")),
                         "estimated_gain": round(values["triple_captain"], 2) if chip_state.get("triple_captain") else None,
                         "reason": f"Adds one extra captain multiplier on {current_lineup['captain'].get('name')} ({tc_gain:.1f} projected points)."})

    thresholds = {"wildcard": 12.0, "free_hit": 7.0, "bench_boost": 15.0, "triple_captain": 8.0}
    available = [chip for chip, gain in values.items() if chip_state.get(chip) and gain >= thresholds[chip]]
    recommended = max(available, key=lambda chip: values[chip]) if available else None
    return {"active_chip": active_chip, "recommended_chip": recommended, "chip_options": chip_options,
            "chip_state": chip_state, "current_lineup": {
                "formation": current_lineup["formation"],
                "captain": _public_player(current_lineup["captain"]),
                "bench_points": round(bench_score, 2),
            }}
