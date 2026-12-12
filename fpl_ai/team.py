from __future__ import annotations

from typing import Any

import requests

from fpl_ai.data import BASE, FPLDataError, _get_json
from fpl_ai.optimizer import CHIP_LABELS, analyze_chips, normalize_chip, optimize_transfers


def _int(value: Any, fallback: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _free_transfers(history: list[dict[str, Any]], chips: list[dict[str, Any]], target_event: int, started_event: int) -> int:
    free = 1
    chip_by_event = {_int(chip.get("event")): normalize_chip(chip.get("name")) for chip in chips}
    for record in sorted(history, key=lambda item: _int(item.get("event"))):
        event = _int(record.get("event"))
        if event < started_event:
            continue
        if event >= target_event:
            break
        if event == started_event:
            free = 1
            continue
        chip = normalize_chip(record.get("active_chip")) or chip_by_event.get(event)
        if chip in {"wildcard", "free_hit"}:
            continue
        used = max(0, _int(record.get("event_transfers")))
        free = min(5, max(0, free - used) + 1)
    return free


def _chip_availability(chips: list[dict[str, Any]], target_event: int, active_chip: str | None) -> dict[str, bool]:
    active = normalize_chip(active_chip)
    normalized = [(normalize_chip(chip.get("name")), _int(chip.get("event"))) for chip in chips]
    state = {}
    for name in CHIP_LABELS:
        if target_event <= 19:
            used = any(chip == name and event <= target_event for chip, event in normalized)
        else:
            used = any(chip == name and event >= 20 and event <= target_event for chip, event in normalized)
        state[name] = not used and active is None
    if any(chip == "free_hit" and event == target_event - 1 for chip, event in normalized):
        state["free_hit"] = False
    return state


def _record_chip(chips: list[dict[str, Any]], picks: dict[str, Any], event: int) -> None:
    """Picks are an independent source when entry history hasn't listed a chip yet."""
    name = normalize_chip(picks.get("active_chip"))
    if name and name in CHIP_LABELS and not any(_int(c.get("event")) == event and normalize_chip(c.get("name")) == name for c in chips):
        chips.append({"name": name, "event": event})


def _chip_at(chips: list[dict[str, Any]], event: int) -> str | None:
    return next((normalize_chip(c.get("name")) for c in chips if _int(c.get("event")) == event), None)


def load_team(entry_id: int, player_feed: dict[str, Any]) -> dict[str, Any]:
    if entry_id <= 0:
        raise FPLDataError("Enter a positive numeric FPL entry ID.")
    entry = _get_json(f"{BASE}/entry/{entry_id}/")
    history_payload = _get_json(f"{BASE}/entry/{entry_id}/history/")
    target_event = _int((player_feed.get("gameweek") or {}).get("id"))
    if not target_event:
        raise FPLDataError("The next FPL gameweek is not available yet.")
    event_history = history_payload.get("current", [])
    source_picks = None
    source_event = None
    pick_error = None
    try:
        source_picks = _get_json(f"{BASE}/entry/{entry_id}/event/{target_event}/picks/")
        source_event = target_event
    except FPLDataError as exc:
        pick_error = exc
        for record in sorted(event_history, key=lambda item: _int(item.get("event")), reverse=True):
            past_event = _int(record.get("event"))
            if past_event >= target_event:
                continue
            try:
                source_picks = _get_json(f"{BASE}/entry/{entry_id}/event/{past_event}/picks/")
                source_event = past_event
                break
            except FPLDataError:
                continue
    if not source_picks:
        raise FPLDataError("Could not find public saved squad picks for this entry. Check the ID or enter the squad manually.") from pick_error

    chips = [dict(chip) for chip in history_payload.get("chips", [])]
    _record_chip(chips, source_picks, source_event)
    restored_from_free_hit = None
    # A completed Free Hit's picks describe a temporary squad, not the permanent
    # squad used for the next deadline. Restore its preceding public selection.
    while source_event < target_event and _chip_at(chips, source_event) == "free_hit":
        restored_from_free_hit = source_event
        previous_event = source_event - 1
        if previous_event < 1:
            raise FPLDataError("The permanent squad before your Free Hit is not public yet. Please try again later.")
        try:
            source_picks = _get_json(f"{BASE}/entry/{entry_id}/event/{previous_event}/picks/")
        except FPLDataError as exc:
            raise FPLDataError("Your Free Hit was detected, but the permanent squad before it could not be loaded. Retry the import.") from exc
        source_event = previous_event
        _record_chip(chips, source_picks, source_event)

    free_hit_events = {_int(c.get("event")) for c in chips if normalize_chip(c.get("name")) == "free_hit"}

    feed_by_id = {player["id"]: player for player in player_feed.get("players", [])}
    roster = []
    entry_picks = source_picks.get("picks", [])
    for pick in entry_picks:
        element = _int(pick.get("element"))
        player = feed_by_id.get(element)
        if not player:
            continue
        owned = dict(player)
        owned["saved_slot"] = _int(pick.get("position"))
        owned["is_captain"] = bool(pick.get("is_captain"))
        owned["is_vice_captain"] = bool(pick.get("is_vice_captain"))
        owned["purchase_price_tenths"] = _int(pick.get("purchase_price"), int(player.get("price_tenths", 0)))
        owned["selling_price_tenths"] = _int(pick.get("selling_price"), int(player.get("price_tenths", 0)))
        roster.append(owned)

    bank = _int((source_picks.get("entry_history") or {}).get("bank"))
    transfers = []
    try:
        transfers = _get_json(f"{BASE}/entry/{entry_id}/transfers/") or []
    except FPLDataError:
        pass
    for transfer in sorted(transfers, key=lambda row: (_int(row.get("event")), str(row.get("time", "")))):
        event = _int(transfer.get("event"))
        if event <= _int(source_event) or event > target_event:
            continue
        if event in free_hit_events and event < target_event:
            continue
        outgoing_id = _int(transfer.get("element_out"))
        incoming_id = _int(transfer.get("element_in"))
        outgoing = next((player for player in roster if player["id"] == outgoing_id), None)
        incoming = feed_by_id.get(incoming_id)
        if outgoing is None or incoming is None:
            continue
        out_cost = _int(transfer.get("element_out_cost"), _sale_price_tenths(outgoing))
        in_cost = _int(transfer.get("element_in_cost"), int(incoming.get("price_tenths", 0)))
        bank += out_cost - in_cost
        bought = dict(incoming)
        for key in ("saved_slot", "is_captain", "is_vice_captain"):
            bought[key] = outgoing.get(key)
        bought["purchase_price_tenths"] = in_cost
        bought["selling_price_tenths"] = in_cost
        roster = [bought if player["id"] == outgoing_id else player for player in roster]

    current_event_record = next((row for row in event_history if _int(row.get("event")) == target_event), None)
    # Public picks often omit purchase/selling prices. Recover recorded purchases
    # where possible; never silently describe a market-price fallback as exact.
    estimated_prices = False
    for owned in roster:
        pick = next((p for p in entry_picks if _int(p.get("element")) == owned["id"]), {})
        if pick.get("selling_price") is not None:
            continue
        buys = [t for t in transfers if _int(t.get("element_in")) == owned["id"] and _int(t.get("event")) <= target_event
                and (_int(t.get("event")) not in free_hit_events or _int(t.get("event")) == target_event)]
        if buys:
            last_buy = max(buys, key=lambda t: str(t.get("time", "")))
            purchase = _int(last_buy.get("element_in_cost"), owned["price_tenths"])
            current_price = owned["price_tenths"]
            owned["purchase_price_tenths"] = purchase
            owned["selling_price_tenths"] = purchase + (current_price - purchase) // 2 if current_price > purchase else current_price
        else:
            estimated_prices = True
    target_transfer_count = sum(1 for transfer in transfers if _int(transfer.get("event")) == target_event)
    if current_event_record:
        target_transfer_count = max(target_transfer_count, _int(current_event_record.get("event_transfers")))
    if source_event == target_event:
        target_transfer_count = max(target_transfer_count, _int((source_picks.get("entry_history") or {}).get("event_transfers")))
    started_event = _int(entry.get("started_event"), 1)
    free_before = _free_transfers(event_history, chips, target_event, started_event)
    pending = normalize_chip(source_picks.get("active_chip")) if source_event == target_event else None
    if not pending:
        pending = next((normalize_chip(chip.get("name")) for chip in chips if _int(chip.get("event")) == target_event), None)
    chip_state = _chip_availability(chips, target_event, pending)
    notes = []
    if restored_from_free_hit:
        notes.append(f"Free Hit used in GW{restored_from_free_hit}. The temporary squad has expired; restored your permanent squad from GW{source_event} and excluded Free Hit transfers.")
    if estimated_prices:
        notes.append("Public picks omit some purchase prices. Selling values for those players use current market prices as estimates; verify the budget in FPL before acting.")
    if source_event != target_event:
        notes.append(f"GW{target_event} picks are not public yet; using the permanent saved squad from GW{source_event} and applying visible later permanent transfers.")
    if len(roster) != 15:
        notes.append(f"The public feed returned {len(roster)} of 15 squad players. The optimizer needs a complete squad.")
    return {
        "entry_id": entry_id,
        "team_name": entry.get("name") or f"{entry.get('player_first_name', '')} {entry.get('player_last_name', '')}".strip(),
        "player_name": f"{entry.get('player_first_name', '')} {entry.get('player_last_name', '')}".strip(),
        "target_event": target_event, "source_event": source_event,
        "bank_tenths": bank, "bank": round(bank / 10, 1),
        "free_transfers": free_before, "transfers_made": target_transfer_count,
        "free_transfers_remaining": max(0, free_before - target_transfer_count),
        "current_hit_cost": max(0, target_transfer_count - free_before) * 4,
        "active_chip": pending, "chips": chip_state,
        "last_gameweek_chip": _chip_at(chips, target_event - 1),
        "source_chip": _chip_at(chips, source_event),
        "chip_history": [{"name": normalize_chip(c.get("name")), "label": CHIP_LABELS.get(normalize_chip(c.get("name")), c.get("name")), "event": _int(c.get("event"))}
                         for c in sorted(chips, key=lambda c: _int(c.get("event"))) if normalize_chip(c.get("name")) in CHIP_LABELS],
        "restored_from_free_hit": restored_from_free_hit,
        "financials_estimated": estimated_prices,
        "players": roster, "notes": notes,
    }


def _sale_price_tenths(player: dict[str, Any]) -> int:
    if player.get("selling_price_tenths") is not None:
        return int(player["selling_price_tenths"])
    return int(player.get("price_tenths", 0))


def recommendations(entry_id: int, feed: dict[str, Any], chip_choice: str = "none") -> dict[str, Any]:
    snapshot = load_team(entry_id, feed)
    if len(snapshot["players"]) != 15:
        raise FPLDataError("A complete 15-player saved squad is required to optimize transfers.")
    from collections import Counter
    if Counter(player.get("position") for player in snapshot["players"]) != Counter({"GK": 2, "DEF": 5, "MID": 5, "FWD": 3}):
        raise FPLDataError("The imported team does not match the FPL 2 GK, 5 DEF, 5 MID, 3 FWD squad rules.")
    chip_choice = normalize_chip(chip_choice) if chip_choice not in {"none", "auto", ""} else chip_choice
    if chip_choice not in {"none", "auto", None, "wildcard", "free_hit", "bench_boost", "triple_captain"}:
        raise FPLDataError("Choose a supported FPL chip.")
    event_ids = [event["id"] for event in feed.get("horizon_gameweeks", [])]
    if not event_ids:
        raise FPLDataError("Upcoming gameweek fixtures are unavailable.")
    chip_advice = analyze_chips(
        snapshot["players"], feed["players"], snapshot["bank_tenths"], snapshot["free_transfers"],
        snapshot["transfers_made"], event_ids, snapshot["chips"], snapshot["active_chip"],
    )
    selected_chip = chip_choice
    if chip_choice == "auto":
        selected_chip = chip_advice.get("recommended_chip") or "none"
    if selected_chip == "none" and snapshot["active_chip"]:
        selected_chip = snapshot["active_chip"]
    pending_chip = normalize_chip(snapshot.get("active_chip"))
    if selected_chip not in {"none", None} and selected_chip != pending_chip and not snapshot["chips"].get(selected_chip, False):
        raise FPLDataError(f"{CHIP_LABELS.get(selected_chip, selected_chip)} is not available for this gameweek.")
    mode = None if selected_chip == "none" else selected_chip
    plan = optimize_transfers(
        snapshot["players"], feed["players"], snapshot["bank_tenths"], snapshot["free_transfers"],
        snapshot["transfers_made"], event_ids, mode,
    )
    extra_moves = []
    if mode not in {"wildcard", "free_hit"}:
        expanded = optimize_transfers(
            snapshot["players"], feed["players"], snapshot["bank_tenths"], snapshot["free_transfers"],
            snapshot["transfers_made"], event_ids, mode, allow_hits=True,
        )
        extra_moves = expanded["transfers"][len(plan["transfers"]):]
        cumulative_hits = 0
        for rank, move in enumerate(extra_moves, 1):
            cumulative_hits += move["hit_cost"]
            move["extra_rank"] = rank
            move["cumulative_hit_cost"] = cumulative_hits
    plan["extra_transfers"] = extra_moves
    plan["extra_transfer_note"] = "Optional paid moves in execution priority. Each depends on the main plan and all preceding optional moves; estimates include each move's hit."
    if mode in {"wildcard", "free_hit"}:
        plan["chip_effect"] = "Permanent unlimited transfers" if mode == "wildcard" else "Temporary one-gameweek squad; original squad restores next deadline"
    elif mode == "bench_boost":
        plan["chip_effect"] = "Bench points included for the first gameweek"
    elif mode == "triple_captain":
        plan["chip_effect"] = "Captain multiplier ×3 for the first gameweek"
    else:
        plan["chip_effect"] = "No chip; regular transfer rules"
    return {
        "team": snapshot,
        "plan": plan,
        "chip_advice": chip_advice,
        "selected_chip": selected_chip or "none",
        "projection_basis": feed.get("forecast_status", {}).get("status"),
        "forecast_status": feed.get("forecast_status"),
        "horizon_gameweeks": feed.get("horizon_gameweeks", []),
    }
