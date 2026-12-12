from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fpl_ai.model import train_from_directory


if __name__ == "__main__":
    result = train_from_directory(ROOT / "data" / "historical")
    print(f"Model trained through {result['trained_through']}")
    print(f"Unseen-season validation MAE: {result['metrics']['mae']} points")
    print(f"Recent-form baseline MAE: {result['metrics']['baseline_mae']} points")
    if result["metrics"]["mae"] >= result["metrics"]["baseline_mae"]:
        print("Note: ML did not beat the baseline on this validation window; inspect before using it for transfers.")
