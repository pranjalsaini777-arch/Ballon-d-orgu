from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "historical"
SEASONS = [f"{year}-{str(year + 1)[-2:]}" for year in range(2019, 2026)]
BASE = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"


def fetch(season: str, gameweek: int) -> tuple[Path, bool]:
    target = DATA_DIR / season / "gws" / f"gw{gameweek}.csv"
    if target.exists() and target.stat().st_size:
        return target, False
    url = f"{BASE}/{season}/gws/gw{gameweek}.csv"
    try:
        response = requests.get(url, timeout=25)
        if response.status_code == 404:
            return target, False
        response.raise_for_status()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.content)
        return target, True
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not download {season} GW{gameweek}: {exc}") from exc


def main() -> None:
    tasks = [(season, gw) for season in SEASONS for gw in range(1, 39)]
    downloaded = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(fetch, season, gw) for season, gw in tasks]
        for future in as_completed(futures):
            _, changed = future.result()
            downloaded += int(changed)
    files = list(DATA_DIR.rglob("gw*.csv"))
    print(f"Historical gameweek files ready: {len(files)} ({downloaded} downloaded)")


if __name__ == "__main__":
    main()
