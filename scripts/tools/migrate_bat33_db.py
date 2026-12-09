"""Idempotent SQLite migration to align Questionnaire 2 with BAT-33 (33 items).

Removes the duplicated sleep item ("Tengo problemas para conciliar el sueño o
permanecer dormido.") from category "Quejas Psicosomáticas" in Questionnaire 2
and renumbers lang_key values as questions.long.q_1..q_33.

Usage:
    python3 scripts/tools/migrate_bat33_db.py --db app/database.sqlite --dry-run
    python3 scripts/tools/migrate_bat33_db.py --db app/database.sqlite
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

DUPLICATE_SLEEP_TEXT = "Tengo problemas para conciliar el sueño o permanecer dormido."
DUPLICATE_CATEGORY = "Quejas Psicosomáticas"

EXPECTED_LONG_ORDER = [
    ("Agotamiento", 8),
    ("Distancia mental", 5),
    ("Deterioro cognitivo", 5),
    ("Deterioro emocional", 5),
    ("Malestar Psicológico", 5),
    ("Quejas Psicosomáticas", 5),
]


def migrate_database(
    db_path: Path,
    dry_run: bool = False,
    delete_duplicate_answers: bool = False,
) -> dict:
    """Apply the BAT-33 question-table cleanup to a SQLite database."""
    if not db_path.exists():
        raise FileNotFoundError(f"Database not found: {db_path}")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        dup_rows = cur.execute(
            """
            SELECT id, text, category, lang_key
            FROM question
            WHERE questionnaire_id = 2
              AND category = ?
              AND text = ?
            ORDER BY id ASC
            """,
            (DUPLICATE_CATEGORY, DUPLICATE_SLEEP_TEXT),
        ).fetchall()

        dup_ids = [row["id"] for row in dup_rows]
        answer_count = 0
        if dup_ids:
            placeholders = ",".join("?" for _ in dup_ids)
            answer_count = cur.execute(
                f"SELECT COUNT(*) FROM answer WHERE question_id IN ({placeholders})",
                dup_ids,
            ).fetchone()[0]

        if not dry_run and dup_ids:
            placeholders = ",".join("?" for _ in dup_ids)
            if answer_count > 0:
                if not delete_duplicate_answers:
                    raise RuntimeError(
                        f"Found {answer_count} existing answer row(s) referencing duplicate "
                        f"question id(s) {dup_ids}. Re-run with --delete-duplicate-answers "
                        "to remove them safely."
                    )
                cur.execute(
                    f"DELETE FROM answer WHERE question_id IN ({placeholders})",
                    dup_ids,
                )
            cur.execute(
                f"DELETE FROM question WHERE id IN ({placeholders})",
                dup_ids,
            )

        remaining = cur.execute(
            """
            SELECT id, category, lang_key
            FROM question
            WHERE questionnaire_id = 2
            ORDER BY id ASC
            """
        ).fetchall()

        # In dry-run mode, simulate removal of dup_ids when computing new lang_keys.
        simulated_remaining = [r for r in remaining if r["id"] not in set(dup_ids)]
        renumbered = 0
        for idx, row in enumerate(simulated_remaining, start=1):
            expected_key = f"questions.long.q_{idx}"
            if row["lang_key"] != expected_key:
                renumbered += 1
                if not dry_run:
                    cur.execute(
                        "UPDATE question SET lang_key = ? WHERE id = ?",
                        (expected_key, row["id"]),
                    )

        if not dry_run:
            conn.commit()
        else:
            conn.rollback()

        return {
            "duplicate_ids_found": dup_ids,
            "duplicate_answers_found": answer_count,
            "remaining_long_questions": len(simulated_remaining),
            "lang_keys_renumbered": renumbered,
            "dry_run": dry_run,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate Questionnaire 2 DB rows to BAT-33.")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("app/database.sqlite"),
        help="Path to SQLite database (default: app/database.sqlite).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect pending changes without modifying the database.",
    )
    parser.add_argument(
        "--delete-duplicate-answers",
        action="store_true",
        help="Also delete any answer rows referencing the removed duplicate question.",
    )
    args = parser.parse_args()

    summary = migrate_database(
        db_path=args.db,
        dry_run=args.dry_run,
        delete_duplicate_answers=args.delete_duplicate_answers,
    )
    print(summary)


if __name__ == "__main__":
    main()
