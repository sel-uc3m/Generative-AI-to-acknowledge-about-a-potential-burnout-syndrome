import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = PROJECT_ROOT / "scripts/eval_results/bat_contexts.jsonl"
OUTPUT_PATH = PROJECT_ROOT / "scripts/eval_results/profile_violin_representative.png"


def load_jsonl(path: Path) -> pd.DataFrame:
    rows = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return pd.json_normalize(rows)


def main() -> None:
    df = load_jsonl(INPUT_PATH)

    required_cols = {"profile", "scores.total_score"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns in JSONL: {missing}")

    representative_mask = df["profile"].astype(str).str.lower() != "edge_case"

    if "dataset_block" in df.columns:
        representative_mask &= df["dataset_block"].astype(str).str.lower() == "representative"

    if "edge_case_type" in df.columns:
        representative_mask &= df["edge_case_type"].isna()

    representative_df = df[representative_mask].copy()

    if representative_df.empty:
        raise ValueError("No representative non-edge-case records found in the input file.")

    # Enforce profile order if present in data
    desired_order = ["healthy", "mild", "moderate", "severe"]
    profile_order = [p for p in desired_order if p in representative_df["profile"].unique()]

    sns.set_theme(style="whitegrid")
    plt.figure(figsize=(9, 5))

    palette = {
        "healthy": "#2ca25f",
        "mild": "#fdd835",
        "moderate": "#fb8c00",
        "severe": "#d7301f",
    }
    plot_palette = {p: palette[p] for p in profile_order} if profile_order else palette

    sns.violinplot(
        data=representative_df,
        x="scores.total_score",
        y="profile",
        hue="profile",
        order=profile_order if profile_order else None,
        hue_order=profile_order if profile_order else None,
        inner="box",
        cut=0,
        density_norm="width",
        linewidth=1.0,
        palette=plot_palette,
        legend=False,
    )

    plt.title("Distribution of BAT Total Scores by Synthetic Profile")
    plt.xlabel("BAT Total Mean Score")
    plt.ylabel("Synthetic Profile")
    plt.xlim(1, 5)
    plt.tight_layout()

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(OUTPUT_PATH, dpi=300)
    plt.close()

    print(f"Saved representative-only violin plot to: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()