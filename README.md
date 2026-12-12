# Ballon d’orgu

An FPL team planner with a pitch view, public entry import, five-gameweek projections, free-transfer planning and chip comparisons.

## Run

Open PowerShell in this folder:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/team. Keep the terminal open. Ctrl+C stops the server.

On a new installation:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Team and transfers

- A chip heading above the team shows confirmed current or previous gameweek chip use, with the gameweek explicitly labelled. Detection combines entry history with the chip recorded on public picks. Completed Free Hits restore the preceding permanent squad and bank for next-gameweek plans; their temporary transfers are excluded.
- Import a public FPL entry ID. Saved starters, captain, vice-captain and substitute order appear on the pitch and bench.
- My Team and Player Pool are separate routes. Team and browsing filters persist locally.
- Shared tiles show club crests, neutral shirt graphics (gold for keepers), availability flags, and selectable fixture/price/points/estimate metrics. Shirt graphics are generic, not replicas of official kits.
- Player Pool supports search, club/position/price/availability filters, sorting, 30-player pagination, in-team markers and keyboard-accessible player details.
- The main regular transfer plan stays within the remaining free transfers. It never adds new hits.
- Optional paid moves follow separately, ranked in execution priority. Each depends on the main plan and earlier optional moves. Cards show individual and cumulative hits, estimated gain after the hit, cost and remaining bank. Follow the full prefix when previewing linked moves.
- Wildcard and Free Hit allow larger plans without hits. Bench Boost and Triple Captain apply to the first projected gameweek. Chip availability is inferred from public history.
- Previewing never changes the saved squad or submits anything to FPL. The full-plan preview uses a suggested XI, clearly distinguished from saved selections.
- Public next-GW picks and transfers may be hidden until the deadline. The import explains the source GW and applies later public transfers where visible. Some purchase prices cannot be recovered; affected selling values are labelled estimates. Check final budget and transfer allowance in FPL.

## Historical model

```powershell
.\.venv\Scripts\python.exe scripts\download_historical.py
.\.venv\Scripts\python.exe scripts\train_model.py
```

Historical data is from [vaastav/Fantasy-Premier-League](https://github.com/vaastav/Fantasy-Premier-League), 2019/20–2025/26. A regularized linear regression uses prior player statistics, form, price, position and venue. The original 2025/26 holdout MAE was 1.105 versus 1.053 for recent form.

## Refresh top-100 managers and retrain

After historical data is downloaded, run:

```powershell
.\.venv\Scripts\python.exe scripts\train_elite.py
```

This fetches the current top 100 overall managers from the official FPL standings, their squads across the last four completed gameweeks, and the selected players’ gameweek histories. It calculates top-100 ownership as a feature and gives more weight to selected-player observations. Actual player points supply the targets. Statistics for each current-season training row are calculated before that gameweek; double-gameweek fixtures are aggregated.

Collection on 12 December 2026 retrieved 100 managers, 400 complete squad snapshots (GW11–14), and 139 player histories with no failed fetches. This added 556 current-season rows. The current-season holdout trained on 180,377 historical and earlier current-season rows and evaluated 139 GW14 observations: MAE 2.043 versus 2.513 for the prior-three-gameweek form baseline. The final forecast fit also includes GW14. Metrics and cohort caveats are saved in `models/metrics.json`.

This is a small, retrospective cohort check. Today’s leaders are selected with knowledge of their overall results, so the result contains selection bias and is not evidence of a prospective season-long gain. Current manager ownership cannot be backfilled as a legitimate feature for older seasons. More rolling, prospectively collected snapshots are needed for broader evaluation. The new holdout is not directly comparable to the original full-season holdout. The app selects learned estimates only when the saved validation MAE beats the form baseline.

Restart the server after retraining, or wait for the 15-minute feed cache to expire. The live app reads the last saved cohort without fetching 400 squads during page loads. Run this command after completed gameweeks to refresh the cohort; the Player Pool shows its date and a stale notice after one day. No automatic schedule is configured.

## Limits and checks

Projections adjust for fixture difficulty, availability, blanks and doubles; later weeks regress toward season points per game. Older point targets use the scoring rules of their own season. Transfer search is a greedy constrained shortlist search, so it does not guarantee a global optimum.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Nine tests cover chip detection from both public sources, active versus completed chips, Free Hit squad/bank restoration, missing permanent picks, and remaining free-transfer limits, paid move prefixes and costs, squad and budget legality, Wildcard rebuilding and scoring chips. Browser checks covered import, saved pitch, reversible preview, player details, search and separate-page navigation. See `DESIGN_REVIEW.md` for layout check results and the design checker’s remaining marketing-page warnings.

## Deploy the full app on Render

[Deploy to Render](https://render.com/deploy?repo=https://github.com/pranjalsaini777-arch/Ballon-d-orgu)

Sign in to Render, select the repository and review the `render.yaml` Blueprint. It defines one **free** Python web service in Singapore, installing `requirements.txt` and running:

```sh
python -m uvicorn app:app --host 0.0.0.0 --port $PORT
```

The same service hosts both the frontend and API. Python 3.13 is selected through `.python-version`; the health check is `/api/health`. The assigned public `onrender.com` address appears once Render completes the deployment. GitHub Pages alone cannot host this Python backend.

The deployment includes the trained model and a compact `models/elite_snapshot.json` containing aggregate top-100 ownership totals and their collection date. Raw manager records and historical CSVs stay excluded. Retraining with `scripts/train_elite.py` also updates this compact snapshot; commit the refreshed model, metrics and snapshot together. The UI shows when the ownership snapshot is stale. Render is configured to redeploy commits to `main`; it does not retrain the model automatically.

Render's free service can sleep when idle, so the first visit may take longer. Startup health does not guarantee the external FPL feed is reachable: after deployment, check the player pool and an entry import on the public URL as well.
