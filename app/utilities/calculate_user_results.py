import logging
from ..models.question import Question

logger = logging.getLogger(__name__)

# Mapping from Spanish DB category labels to internal English keys.
CATEGORY_MAP = {
    "Agotamiento": "exhaustion",
    "Distancia mental": "mental_distance",
    "Deterioro cognitivo": "cognitive_deterioration",
    "Deterioro emocional": "emotional_deterioration",
    "Malestar Psicológico": "psychological_distress",
    "Quejas Psicosomáticas": "psychosomatic_complaints",
}

CORE_CATEGORIES = (
    "exhaustion",
    "mental_distance",
    "cognitive_deterioration",
    "emotional_deterioration",
)

SECONDARY_SUBSCALE_CATEGORIES = (
    "psychological_distress",
    "psychosomatic_complaints",
)

CATEGORIES = (*CORE_CATEGORIES, *SECONDARY_SUBSCALE_CATEGORIES)

# Official Flemish statistical norms from Schaufeli, De Witte, & Desart (2020),
# Burnout Assessment Tool (BAT) Test Manual v2.0 (N = 1,500):
# - "short" (BAT-12): Table 69, p. 116
# - "long" core (BAT-23): Table 60, p. 109
# - "long" secondary symptoms combined (Sec, 10 items): Table 62, p. 110
BAT_THRESHOLDS_BY_QUESTIONNAIRE = {
    "short": {
        "total_score": ((1.00, 1.50), (1.51, 2.35), (2.36, 3.17), (3.18, float("inf"))),
        "exhaustion": ((1.00, 1.66), (1.67, 2.99), (3.00, 3.99), (4.00, float("inf"))),
        "mental_distance": ((1.00, 1.00), (1.01, 2.65), (2.66, 3.99), (4.00, float("inf"))),
        "cognitive_deterioration": ((1.00, 1.66), (1.67, 2.33), (2.34, 3.32), (3.33, float("inf"))),
        "emotional_deterioration": ((1.00, 1.00), (1.01, 2.00), (2.01, 3.00), (3.01, float("inf"))),
    },
    "long": {
        "total_score": ((1.00, 1.60), (1.61, 2.40), (2.41, 3.29), (3.30, float("inf"))),
        "exhaustion": ((1.00, 1.75), (1.76, 2.70), (2.71, 3.74), (3.75, float("inf"))),
        "mental_distance": ((1.00, 1.20), (1.21, 2.40), (2.41, 3.59), (3.60, float("inf"))),
        "cognitive_deterioration": ((1.00, 1.80), (1.81, 2.59), (2.60, 3.39), (3.40, float("inf"))),
        "emotional_deterioration": ((1.00, 1.20), (1.21, 2.19), (2.20, 3.19), (3.20, float("inf"))),
        "secondary_symptoms": ((1.00, 1.70), (1.71, 2.75), (2.76, 3.50), (3.51, float("inf"))),
    },
}

THRESHOLDS = BAT_THRESHOLDS_BY_QUESTIONNAIRE["long"]

SCORES = {
    "es": ("bajo", "normal", "alto", "muy_alto"),
    "en": ("low", "normal", "high", "very_high"),
}

CATEGORY_NAMES = {
    "es": {
        "total_score": "puntuacion_total",
        "exhaustion": "agotamiento",
        "mental_distance": "distancia_mental",
        "cognitive_deterioration": "deterioro_cognitivo",
        "emotional_deterioration": "deterioro_emocional",
        "secondary_symptoms": "sintomas_secundarios",
    },
    "en": {
        "total_score": "total_score",
        "exhaustion": "exhaustion",
        "mental_distance": "mental_distance",
        "cognitive_deterioration": "cognitive_deterioration",
        "emotional_deterioration": "emotional_deterioration",
        "secondary_symptoms": "secondary_symptoms",
    },
}

VALUE_MAP = {
    "Nunca": 1,
    "Raramente": 2,
    "Algunas veces": 3,
    "A veces": 3,
    "A menudo": 4,
    "Siempre": 5,
}

NORM_TABLE_DISPLAY = {
    "short": {
        "low": {
            "total_score": "1.00 - 1.50",
            "exhaustion": "1.00 - 1.66",
            "mental_distance": "1.00",
            "emotional_deterioration": "1.00",
            "cognitive_deterioration": "1.00 - 1.66",
        },
        "normal": {
            "total_score": "1.51 - 2.35",
            "exhaustion": "1.67 - 2.99",
            "mental_distance": "1.01 - 2.65",
            "emotional_deterioration": "1.01 - 2.00",
            "cognitive_deterioration": "1.67 - 2.33",
        },
        "high": {
            "total_score": "2.36 - 3.17",
            "exhaustion": "3.00 - 3.99",
            "mental_distance": "2.66 - 3.99",
            "emotional_deterioration": "2.01 - 3.00",
            "cognitive_deterioration": "2.34 - 3.32",
        },
        "very_high": {
            "total_score": "3.18 - 5.00",
            "exhaustion": "4.00 - 5.00",
            "mental_distance": "4.00 - 5.00",
            "emotional_deterioration": "3.01 - 5.00",
            "cognitive_deterioration": "3.33 - 5.00",
        },
    },
    "long": {
        "low": {
            "total_score": "1.00 - 1.60",
            "exhaustion": "1.00 - 1.75",
            "mental_distance": "1.00 - 1.20",
            "emotional_deterioration": "1.00 - 1.20",
            "cognitive_deterioration": "1.00 - 1.80",
            "secondary_symptoms": "1.00 - 1.70",
        },
        "normal": {
            "total_score": "1.61 - 2.40",
            "exhaustion": "1.76 - 2.70",
            "mental_distance": "1.21 - 2.40",
            "emotional_deterioration": "1.21 - 2.19",
            "cognitive_deterioration": "1.81 - 2.59",
            "secondary_symptoms": "1.71 - 2.75",
        },
        "high": {
            "total_score": "2.41 - 3.29",
            "exhaustion": "2.71 - 3.74",
            "mental_distance": "2.41 - 3.59",
            "emotional_deterioration": "2.20 - 3.19",
            "cognitive_deterioration": "2.60 - 3.39",
            "secondary_symptoms": "2.76 - 3.50",
        },
        "very_high": {
            "total_score": "3.30 - 5.00",
            "exhaustion": "3.75 - 5.00",
            "mental_distance": "3.60 - 5.00",
            "emotional_deterioration": "3.20 - 5.00",
            "cognitive_deterioration": "3.40 - 5.00",
            "secondary_symptoms": "3.51 - 5.00",
        },
    },
}


def get_norm_table_display(questionnaire_type: str) -> dict:
    """Return formatted BAT-12 or BAT-23/Sec norm ranges for template rendering."""
    q_type = "long" if questionnaire_type == "long" else "short"
    return NORM_TABLE_DISPLAY[q_type]


def _classify_score(
    avg: float,
    thresholds: tuple,
    language: str = "es",
    empty_value: object = "-",
) -> dict:
    """Classify a rounded average score into BAT norm bands."""
    scores = SCORES.get(language, SCORES["es"])
    classification = {level: empty_value for level in scores}
    avg_r = round(avg, 2)

    if avg_r <= thresholds[0][1]:
        classification[scores[0]] = avg_r
    elif avg_r <= thresholds[1][1]:
        classification[scores[1]] = avg_r
    elif avg_r <= thresholds[2][1]:
        classification[scores[2]] = avg_r
    else:
        classification[scores[3]] = avg_r
    return classification


def compute_classified_results(
    scored_items: list[tuple[str, float, int | None]],
    language: str = "es",
    questionnaire_type: str | None = None,
    empty_value: object = "-",
) -> tuple[dict, str]:
    """Compute BAT-12 or BAT-33 classified results from (category, score, questionnaire_id).

    total_score averages strictly the core items (12 for 'short', 23 for 'long').
    Secondary items (psychological_distress + psychosomatic_complaints) are excluded
    from total_score and scored as a combined 'secondary_symptoms' index (Table 62).
    """
    inferred_type = questionnaire_type if questionnaire_type in ("short", "long") else None
    category_scores = {cat: {"score": 0.0, "count": 0} for cat in CATEGORIES}

    for raw_category, score, questionnaire_id in scored_items:
        category_key = CATEGORY_MAP.get(raw_category)
        if category_key is None or category_key not in category_scores:
            logger.warning(f"Categoría no reconocida: '{raw_category}'")
            continue
        if inferred_type is None and (
            questionnaire_id == 2 or category_key in SECONDARY_SUBSCALE_CATEGORIES
        ):
            inferred_type = "long"
        category_scores[category_key]["score"] += float(score)
        category_scores[category_key]["count"] += 1

    resolved_type = inferred_type or "short"
    thresholds = BAT_THRESHOLDS_BY_QUESTIONNAIRE[resolved_type]
    cat_names = CATEGORY_NAMES.get(language, CATEGORY_NAMES["es"])

    core_score_sum = sum(category_scores[c]["score"] for c in CORE_CATEGORIES)
    core_count = sum(category_scores[c]["count"] for c in CORE_CATEGORIES)
    total_avg = (core_score_sum / core_count) if core_count > 0 else 0.0

    results = {
        cat_names["total_score"]: _classify_score(
            total_avg, thresholds["total_score"], language, empty_value=empty_value
        ),
    }

    for category in CORE_CATEGORIES:
        count = category_scores[category]["count"]
        avg = (category_scores[category]["score"] / count) if count > 0 else 0.0
        results[cat_names[category]] = _classify_score(
            avg, thresholds[category], language, empty_value=empty_value
        )

    sec_count = sum(category_scores[c]["count"] for c in SECONDARY_SUBSCALE_CATEGORIES)
    if resolved_type == "long" and sec_count > 0:
        sec_score_sum = sum(category_scores[c]["score"] for c in SECONDARY_SUBSCALE_CATEGORIES)
        sec_avg = sec_score_sum / sec_count
        results[cat_names["secondary_symptoms"]] = _classify_score(
            sec_avg, thresholds["secondary_symptoms"], language, empty_value=empty_value
        )

    return results, resolved_type


def calculate_user_results(
    answers: list[dict],
    language: str = "es",
    questionnaire_type: str | None = None,
) -> dict:
    """Calculate classified BAT results from submitted {'question_id', 'answer'} dicts."""
    question_ids = [ans["question_id"] for ans in answers if "question_id" in ans]
    questions_by_id = (
        {q.id: q for q in Question.query.filter(Question.id.in_(question_ids)).all()}
        if question_ids
        else {}
    )

    scored_items = []
    for answer in answers:
        question = questions_by_id.get(answer.get("question_id"))
        if question is None:
            continue
        score = VALUE_MAP.get(answer.get("answer"))
        if score is None:
            logger.warning(
                f"Respuesta no reconocida: '{answer.get('answer')}' para pregunta {answer.get('question_id')}"
            )
            continue
        scored_items.append((question.category, score, question.questionnaire_id))

    results, _ = compute_classified_results(
        scored_items,
        language=language,
        questionnaire_type=questionnaire_type,
        empty_value="-",
    )
    return results


def calculate_results_from_answer_rows(
    answer_rows: list,
    language: str = "es",
    questionnaire_type: str | None = None,
    empty_value: object = "-",
) -> tuple[dict, str]:
    """Calculate classified BAT results from SQLAlchemy Answer ORM rows."""
    if not answer_rows:
        resolved_type = questionnaire_type if questionnaire_type in ("short", "long") else "short"
        return compute_classified_results(
            [], language=language, questionnaire_type=resolved_type, empty_value=empty_value
        )

    question_ids = {ans.question_id for ans in answer_rows}
    questions_by_id = {
        q.id: q for q in Question.query.filter(Question.id.in_(question_ids)).all()
    }

    scored_items = []
    for ans in answer_rows:
        question = questions_by_id.get(ans.question_id)
        if question is None:
            continue
        scored_items.append((question.category, ans.score, question.questionnaire_id))

    return compute_classified_results(
        scored_items,
        language=language,
        questionnaire_type=questionnaire_type,
        empty_value=empty_value,
    )
