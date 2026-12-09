import argparse
import json
import random
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Use centralized constants
from scripts.tools.constants import (
    BAT_PROFILE_MEANS as PROFILE_MEANS,
    BAT_THRESHOLDS_BY_QUESTIONNAIRE,
    CORE_CATEGORIES,
    DIAG_INPUT_DEFAULT,
    EXPECTED_LEVELS_BY_LANGUAGE as LANG_LEVELS,
    INTERNAL_TO_LOCALIZED_CATEGORIES as LANG_CATEGORY_NAMES,
    QUESTIONNAIRE_STRUCTURES as QUESTIONNAIRE_CATEGORIES,
    SECONDARY_SUBSCALE_CATEGORIES,
)

"""Generate synthetic BAT contexts preserving plausible score distributions."""


DEFAULT_QUESTIONNAIRE = "long"
DEFAULT_LANGUAGE = "en"
DEFAULT_SEED = 42
DEFAULT_BASE_STD = 0.22
DEFAULT_CATEGORY_STD = 0.28
DEFAULT_ITEM_STD = 0.45
EDGE_CASE_TYPES = (
    "all_low",
    "all_mid",
    "all_high",
    "zigzag",
    "one_category_high_rest_low",
)


def classify(avg: float, thresholds: tuple, levels: tuple) -> dict:
    """Return one-hot style level mapping for a rounded BAT average score."""
    avg_r = round(avg, 2)
    result = {level: "-" for level in levels}
    if avg_r <= thresholds[0][1]:
        result[levels[0]] = avg_r
        return result
    if avg_r <= thresholds[1][1]:
        result[levels[1]] = avg_r
        return result
    if avg_r <= thresholds[2][1]:
        result[levels[2]] = avg_r
        return result
    result[levels[3]] = avg_r
    return result


def sample_item_score(target: float, item_std: float) -> int:
    """Sample a Likert-like integer score in range [1, 5]."""
    raw = random.gauss(target, item_std)
    score = int(round(raw))
    return max(1, min(5, score))


def generate_one(
    questionnaire: str,
    language: str,
    profile: str,
    base_std: float,
    category_std: float,
    item_std: float,
) -> dict:
    """Generate one synthetic individual and derive BAT-compatible outputs."""
    category_counts = QUESTIONNAIRE_CATEGORIES[questionnaire]
    base = random.gauss(PROFILE_MEANS[profile], base_std)
    category_item_scores = {}

    for category, count in category_counts.items():
        category_shift = random.gauss(0.0, category_std)
        category_target = base + category_shift
        item_scores = [sample_item_score(category_target, item_std) for _ in range(count)]
        category_item_scores[category] = item_scores

    return build_record_from_item_scores(
        questionnaire=questionnaire,
        language=language,
        profile=profile,
        category_item_scores=category_item_scores,
    )


def build_record_from_item_scores(
    questionnaire: str,
    language: str,
    profile: str,
    category_item_scores: dict,
) -> dict:
    """Build a BAT-compliant record from explicit per-category item scores.

    total_score averages strictly the core items (23 for 'long', 12 for 'short').
    For 'long' (BAT-33), secondary symptoms are scored as a single combined 10-item
    index (Table 62); individual secondary subscales are kept only as descriptive
    means in 'scores' without fabricated threshold classifications.
    """
    category_counts = QUESTIONNAIRE_CATEGORIES[questionnaire]
    thresholds = BAT_THRESHOLDS_BY_QUESTIONNAIRE[questionnaire]

    category_averages = {
        category: round(sum(scores) / len(scores), 2)
        for category, scores in category_item_scores.items()
    }

    core_scores = [
        score
        for category in CORE_CATEGORIES
        for score in category_item_scores[category]
    ]
    total_avg = round(sum(core_scores) / len(core_scores), 2)

    levels = LANG_LEVELS[language]
    category_names = LANG_CATEGORY_NAMES[language]

    results = {
        category_names["total_score"]: classify(total_avg, thresholds["total_score"], levels)
    }

    for category in CORE_CATEGORIES:
        results[category_names[category]] = classify(
            category_averages[category],
            thresholds[category],
            levels,
        )

    summary_scores = {category_names["total_score"]: total_avg}
    for category in CORE_CATEGORIES:
        summary_scores[category_names[category]] = category_averages[category]

    if questionnaire == "long":
        secondary_scores = [
            score
            for category in SECONDARY_SUBSCALE_CATEGORIES
            for score in category_item_scores[category]
        ]
        secondary_avg = round(sum(secondary_scores) / len(secondary_scores), 2)
        results[category_names["secondary_symptoms"]] = classify(
            secondary_avg,
            thresholds["secondary_symptoms"],
            levels,
        )
        summary_scores[category_names["secondary_symptoms"]] = secondary_avg
        for category in SECONDARY_SUBSCALE_CATEGORIES:
            if category in category_averages:
                summary_scores[category_names[category]] = category_averages[category]

    category_levels = {}
    for category_label, level_map in results.items():
        for level_name, value in level_map.items():
            if value != "-":
                category_levels[category_label] = level_name
                break

    return {
        "profile": profile,
        "questionnaire": questionnaire,
        "language": language,
        "scores": summary_scores,
        "levels": category_levels,
        "results": results,
    }


def generate_edge_case(
    questionnaire: str,
    language: str,
    edge_case_type: str,
    focus_category: str | None = None,
) -> dict:
    """Generate one deterministic edge-case BAT record."""
    category_counts = QUESTIONNAIRE_CATEGORIES[questionnaire]
    categories = list(category_counts.keys())

    category_item_scores = {}
    if edge_case_type == "all_low":
        for category, count in category_counts.items():
            category_item_scores[category] = [1] * count

    elif edge_case_type == "all_mid":
        for category, count in category_counts.items():
            category_item_scores[category] = [3] * count

    elif edge_case_type == "all_high":
        for category, count in category_counts.items():
            category_item_scores[category] = [5] * count

    elif edge_case_type == "zigzag":
        for category_index, category in enumerate(categories):
            count = category_counts[category]
            start_with_high = category_index % 2 == 0
            category_item_scores[category] = [
                5 if ((item_index % 2 == 0) == start_with_high) else 1
                for item_index in range(count)
            ]

    elif edge_case_type == "one_category_high_rest_low":
        if focus_category is None:
            raise ValueError("focus_category is required for one_category_high_rest_low")
        if focus_category not in category_counts:
            raise ValueError(f"Unknown focus category: {focus_category}")
        for category, count in category_counts.items():
            fill_value = 5 if category == focus_category else 1
            category_item_scores[category] = [fill_value] * count

    else:
        raise ValueError(f"Unknown edge case type: {edge_case_type}")

    record = build_record_from_item_scores(
        questionnaire=questionnaire,
        language=language,
        profile="edge_case",
        category_item_scores=category_item_scores,
    )
    record["edge_case_type"] = edge_case_type
    if focus_category is not None:
        record["edge_case_focus_category"] = focus_category
    return record


def exact_balanced_profile_sequence(samples: int) -> list:
    """Build an exact-length profile sequence with balanced profile quotas."""
    names = list(PROFILE_MEANS.keys())
    profile_count = len(names)
    base_quota = samples // profile_count
    remainder = samples % profile_count

    quota_counts = {name: base_quota for name in names}
    for index in range(remainder):
        quota_counts[names[index]] += 1

    sequence = []
    for name in names:
        sequence.extend([name] * quota_counts[name])
    random.shuffle(sequence)
    return sequence


def main() -> None:
    """CLI entry point for bulk synthetic BAT generation."""
    parser = argparse.ArgumentParser(
        description="Generate synthetic BAT contexts with representative and fixed edge-case blocks.",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog=(
            "Representative block:\n"
            "  exact balanced quotas across healthy, mild, moderate, severe.\n"
            "\n"
            "Edge-case block (always included, fixed suite):\n"
            "  all_low, all_high, zigzag, and one_category_high_rest_low for each category."
        ),
    )
    parser.add_argument("--samples", type=int, default=1000)
    parser.add_argument("--output", type=str, default=DIAG_INPUT_DEFAULT)
    args = parser.parse_args()

    if args.samples < 1:
        parser.error("--samples must be >= 1")

    random.seed(DEFAULT_SEED)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    profile_counts = {name: 0 for name in PROFILE_MEANS.keys()}
    edge_case_counts = {name: 0 for name in EDGE_CASE_TYPES}
    one_high_focus_counts = {
        category: 0 for category in QUESTIONNAIRE_CATEGORIES[DEFAULT_QUESTIONNAIRE].keys()
    }
    sampled_profiles = exact_balanced_profile_sequence(args.samples)

    categories = list(QUESTIONNAIRE_CATEGORIES[DEFAULT_QUESTIONNAIRE].keys())
    edge_case_sequence = [
        ("all_low", None),
        ("all_mid", None),
        ("all_high", None),
        ("zigzag", None),
    ]
    edge_case_sequence.extend(
        ("one_category_high_rest_low", category) for category in categories
    )

    with output_path.open("w", encoding="utf-8") as file:
        sample_id = 1

        for profile in sampled_profiles:
            profile_counts[profile] += 1
            record = generate_one(
                questionnaire=DEFAULT_QUESTIONNAIRE,
                language=DEFAULT_LANGUAGE,
                profile=profile,
                base_std=DEFAULT_BASE_STD,
                category_std=DEFAULT_CATEGORY_STD,
                item_std=DEFAULT_ITEM_STD,
            )
            record["dataset_block"] = "representative"
            record["id"] = sample_id
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            sample_id += 1

        for edge_case_type, focus_category in edge_case_sequence:
            edge_case_counts[edge_case_type] += 1
            if edge_case_type == "one_category_high_rest_low":
                one_high_focus_counts[focus_category] += 1

            record = generate_edge_case(
                questionnaire=DEFAULT_QUESTIONNAIRE,
                language=DEFAULT_LANGUAGE,
                edge_case_type=edge_case_type,
                focus_category=focus_category,
            )
            record["dataset_block"] = "edge_case"
            record["id"] = sample_id
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            sample_id += 1

            total_generated = args.samples + len(edge_case_sequence)
    print(f"Generated {total_generated} synthetic BAT contexts at {output_path}")
    print(json.dumps(profile_counts, ensure_ascii=False))
    print(json.dumps(edge_case_counts, ensure_ascii=False))
    print(json.dumps(one_high_focus_counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
