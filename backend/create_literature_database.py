"""Створення SQLite-каталогу літератури (лише стандартна бібліотека).

Із папки CapstoneProject:
    python -m backend.create_literature_database
    python -m backend.create_literature_database --db data/literature.sqlite3

Схема відповідає docs/LITERATURE_DATASET_STRUCTURE_UK.txt без вилучених полів.
Списки зберігаються як JSON. Невідомі час, складність і самостійність читання
мають NULL, а не вигадані оцінки. Існуючі таблиці щоденника не змінюються.
"""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "literature.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS markers (
    marker_id TEXT PRIMARY KEY NOT NULL,
    name_uk TEXT NOT NULL,
    description_uk TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('book', 'article')),
    title TEXT NOT NULL,
    authors TEXT NOT NULL CHECK (json_valid(authors) AND json_type(authors) = 'array'),
    year INTEGER CHECK (year IS NULL OR year BETWEEN 1000 AND 9999),
    language TEXT NOT NULL, -- Мова конкретного видання (en, uk); не мова інтерфейсу.
    url TEXT,
    access_type TEXT NOT NULL CHECK (access_type IN ('open_access', 'purchase', 'library')),
    review_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (review_status IN ('draft', 'reviewed', 'excluded')),
    review_note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reading_units (
    unit_id TEXT PRIMARY KEY NOT NULL,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    unit_type TEXT NOT NULL CHECK (unit_type IN ('chapter', 'section', 'article')),
    title TEXT NOT NULL,
    chapter_number TEXT,
    locator TEXT NOT NULL,
    summary TEXT NOT NULL,
    topics TEXT NOT NULL CHECK (json_valid(topics) AND json_type(topics) = 'array'),
    reading_goal TEXT NOT NULL,
    content_type TEXT NOT NULL CHECK (content_type IN ('explanation', 'exercise', 'practical_guide')),
    estimated_minutes INTEGER CHECK (estimated_minutes IS NULL OR estimated_minutes > 0),
    difficulty TEXT CHECK (difficulty IS NULL OR difficulty IN ('easy', 'medium', 'advanced')),
    standalone INTEGER CHECK (standalone IS NULL OR standalone IN (0, 1)),
    prerequisite_unit_ids TEXT NOT NULL DEFAULT '[]'
        CHECK (json_valid(prerequisite_unit_ids) AND json_type(prerequisite_unit_ids) = 'array')
);
CREATE TABLE IF NOT EXISTS recommendation_mappings (
    mapping_id TEXT PRIMARY KEY NOT NULL,
    unit_id TEXT NOT NULL REFERENCES reading_units(unit_id),
    primary_marker TEXT NOT NULL REFERENCES markers(marker_id),
    secondary_markers TEXT NOT NULL DEFAULT '[]'
        CHECK (json_valid(secondary_markers) AND json_type(secondary_markers) = 'array'),
    relevance_grade INTEGER NOT NULL CHECK (relevance_grade IN (0, 1, 2, 3)),
    rationale TEXT NOT NULL,
    recommendation_reason TEXT NOT NULL,
    evidence_locator TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (review_status IN ('draft', 'reviewed', 'rejected')),
    UNIQUE(unit_id, primary_marker, secondary_markers)
);
CREATE INDEX IF NOT EXISTS literature_source_language_idx ON sources(language);
CREATE INDEX IF NOT EXISTS literature_unit_source_idx ON reading_units(source_id);
CREATE INDEX IF NOT EXISTS literature_profile_idx
    ON recommendation_mappings(primary_marker, review_status, relevance_grade);
"""


def encode_list(values):
    return json.dumps(values, ensure_ascii=False, separators=(',', ':'))


@contextmanager
def connect(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def create_schema(connection):
    """Повторний виклик не видаляє даних. Викликати до транзакції наповнення."""
    connection.executescript(SCHEMA)
    # JSON-масив вторинних міток перевіряється і при INSERT, і при UPDATE.
    for operation in ('INSERT', 'UPDATE'):
        connection.execute(f"""
        CREATE TRIGGER IF NOT EXISTS literature_secondary_{operation.lower()}
        BEFORE {operation} ON recommendation_mappings
        BEGIN
            SELECT CASE WHEN EXISTS (
                SELECT 1 FROM json_each(NEW.secondary_markers) j
                WHERE j.type != 'text' OR j.value = NEW.primary_marker
                OR NOT EXISTS (SELECT 1 FROM markers m WHERE m.marker_id = j.value)
            ) THEN RAISE(ABORT, 'Invalid secondary marker') END;
            SELECT CASE WHEN NEW.secondary_markers != (
                SELECT json_group_array(value) FROM (
                    SELECT DISTINCT value FROM json_each(NEW.secondary_markers) ORDER BY value
                )
            ) THEN RAISE(ABORT, 'Secondary markers must be sorted, unique, compact JSON') END;
        END
        """)
    for operation in ('DELETE', 'UPDATE'):
        connection.execute(f"""
        CREATE TRIGGER IF NOT EXISTS literature_marker_{operation.lower()}
        BEFORE {operation} ON markers
        WHEN EXISTS (
            SELECT 1 FROM recommendation_mappings r, json_each(r.secondary_markers) j
            WHERE j.value = OLD.marker_id
        ) {'AND NEW.marker_id != OLD.marker_id' if operation == 'UPDATE' else ''}
        BEGIN SELECT RAISE(ABORT, 'Marker used by a secondary profile'); END
        """)


def validate_catalog(connection):
    """Перевірка FK, JSON-списків, передумов і циклів перед commit."""
    if connection.execute('PRAGMA foreign_key_check').fetchall():
        raise ValueError('Порушено зовнішні ключі')
    for table, columns in (
        ('sources', ('authors',)),
        ('reading_units', ('topics', 'prerequisite_unit_ids')),
        ('recommendation_mappings', ('secondary_markers',)),
    ):
        for row in connection.execute(f'SELECT * FROM {table}'):
            for column in columns:
                values = json.loads(row[column])
                if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
                    raise ValueError(f'Некоректний список {table}.{column}')
                if len(values) != len(set(values)):
                    raise ValueError(f'Повторення у {table}.{column}')
    graph = {r['unit_id']: json.loads(r['prerequisite_unit_ids'])
             for r in connection.execute('SELECT unit_id, prerequisite_unit_ids FROM reading_units')}
    visited, active = set(), set()

    def visit(unit):
        if unit not in graph:
            raise ValueError(f'Відсутній попередній матеріал: {unit}')
        if unit in active:
            raise ValueError('Циклічна залежність матеріалів')
        if unit in visited:
            return
        active.add(unit)
        for previous in graph[unit]:
            visit(previous)
        active.remove(unit)
        visited.add(unit)

    for unit in graph:
        visit(unit)
    for row in connection.execute("SELECT * FROM recommendation_mappings WHERE review_status='reviewed'"):
        if not row['rationale'].strip() or not row['evidence_locator'].strip():
            raise ValueError('Перевірене зіставлення потребує обґрунтування і локатора')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    with connect(args.db) as connection:
        create_schema(connection)
        validate_catalog(connection)
    print(f'Створено/перевірено 4 таблиці: {args.db.resolve()}')


if __name__ == '__main__':
    main()
