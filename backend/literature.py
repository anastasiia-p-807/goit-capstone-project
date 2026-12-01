from datetime import datetime, timezone
from contextlib import closing
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel
from .preferences import get_preferences

logger = logging.getLogger(__name__)
DEFAULT_CATALOG = Path(__file__).resolve().parents[2] / 'data/literature.sqlite3'
CRISIS = {'passive_death_wish', 'suicidal_ideation'}


class ReadingAction(BaseModel):
    state: Literal['saved', 'read', 'dismissed', 'none']
    reason: Literal['not_my_topic', 'too_difficult', 'already_read', 'other'] | None = None


class Literature:
    def __init__(self, database, catalog_path=None):
        self.database = database
        self.path = Path(catalog_path or os.getenv('STILL_LITERATURE_DATABASE', str(DEFAULT_CATALOG)))
        with database.connect() as connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS reading_states (
                user_id TEXT NOT NULL REFERENCES users(id),
                unit_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('saved','read','dismissed')),
                reason TEXT CHECK(reason IS NULL OR reason IN
                    ('not_my_topic','too_difficult','already_read','other')),
                updated_at TEXT NOT NULL,
                PRIMARY KEY(user_id, unit_id)
            )''')

    def catalog(self):
        # mode=ro never creates a missing catalog or modifies editorial review.
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                units = {}
                for row in conn.execute('''SELECT u.*, s.title AS book_title, s.authors,
                        s.language, s.url, s.access_type, s.review_status AS source_status
                        FROM reading_units u JOIN sources s USING(source_id)
                        WHERE s.review_status IN ('reviewed','draft') '''):
                    item = dict(row)
                    for key in ('authors', 'topics', 'prerequisite_unit_ids'):
                        item[key] = json.loads(item[key])
                    units[item['unit_id']] = item
                mappings = [dict(row) for row in conn.execute('''SELECT * FROM recommendation_mappings
                    WHERE review_status IN ('reviewed','draft') AND relevance_grade >= 2''')]
                for mapping in mappings:
                    mapping['secondary_markers'] = json.loads(mapping['secondary_markers'])
                topics = [dict(row) for row in conn.execute('SELECT marker_id, name_uk FROM markers ORDER BY marker_id')
                          if row['marker_id'] not in CRISIS]
                return units, mappings, topics
        except (sqlite3.Error, ValueError, OSError):
            logger.warning('Literature catalog unavailable; journal remains available')
            return None

    def states(self, user_id):
        with self.database.connect() as conn:
            return {row['unit_id']: dict(row) for row in conn.execute(
                'SELECT * FROM reading_states WHERE user_id=?', (user_id,))}

    def library(self, user_id):
        """Browse books and chapters independently of personal marker matching."""
        language = get_preferences(self.database, user_id)['reading_language']
        catalog = self.catalog()
        if catalog is None:
            raise HTTPException(503, 'Reading catalogue is temporarily unavailable.')
        units, _, _ = catalog
        books = {}
        for unit in sorted(units.values(), key=lambda u: (u['book_title'], int(u['chapter_number'] or 0))):
            if unit['language'] != language or unit['source_status'] != 'reviewed':
                continue
            book = books.setdefault(unit['source_id'], {
                'source_id': unit['source_id'], 'title': unit['book_title'],
                'authors': unit['authors'], 'language': unit['language'],
                'url': unit['url'], 'access_type': unit['access_type'], 'units': [],
            })
            book['units'].append({key: unit[key] for key in
                ('unit_id', 'title', 'chapter_number', 'summary', 'reading_goal', 'locator', 'topics')})
        return {'items': list(books.values()), 'language': language}

    @staticmethod
    def card(unit, mapping, state=None):
        # Internal rationale and clinical marker labels are not user-facing copy.
        keys = ('unit_id', 'title', 'book_title', 'authors', 'language', 'url', 'access_type',
                'chapter_number', 'summary', 'reading_goal', 'estimated_minutes', 'difficulty',
                'standalone', 'prerequisite_unit_ids')
        return {**{key: unit[key] for key in keys},
                'reason': mapping['recommendation_reason'],
                'review_status': 'draft' if unit['source_status'] == 'draft' else mapping['review_status'],
                'state': state['state'] if state else None}

    def collection(self, user_id, section='recommended', entry_id=None, topic=None, preview=False):
        if preview and (entry_id or not topic or section != 'recommended'):
            raise HTTPException(422, 'Preview requires a selected topic and cannot use a journal entry.')
        reading_language = get_preferences(self.database, user_id)['reading_language']
        basis = None
        analysis = {}
        if section == 'recommended' and not preview:
            with self.database.connect() as conn:
                if entry_id:
                    row = conn.execute('SELECT * FROM entries WHERE id=? AND user_id=?', (entry_id, user_id)).fetchone()
                    if row is None:
                        raise HTTPException(404, 'Entry not found.')
                else:
                    row = conn.execute('SELECT * FROM entries WHERE user_id=? ORDER BY updated_at DESC, created_at DESC, id DESC LIMIT 1', (user_id,)).fetchone()
            if row:
                basis = {'entry_id': row['id'], 'entry_date': row['entry_date'], 'title': row['title']}
                analysis = json.loads(row['analysis'])
        result = {'items': [], 'basis': basis, 'preview': preview, 'topics': [], 'status': 'empty', 'reading_language': reading_language}
        threshold = analysis.get('threshold', 0.5)
        if not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
            threshold = 0.5
        markers = sorted([m for m in analysis.get('markers', analysis.get('emotions', []))
                          if isinstance(m.get('score'), (int, float)) and math.isfinite(m['score'])
                          and m['score'] >= threshold], key=lambda m: (-m['score'], m['label']))
        if section == 'recommended' and not preview and any(m['label'] in CRISIS for m in markers):
            return {**result, 'status': 'support'}
        catalog = self.catalog()
        if catalog is None:
            return {**result, 'status': 'catalog_unavailable'}
        units, mappings, topics = catalog
        result['topics'] = topics
        if topic and topic not in {t['marker_id'] for t in topics}:
            raise HTTPException(422, 'Unknown reading topic.')
        states = self.states(user_id)
        if section != 'recommended':
            best = {}
            for mapping in sorted(mappings, key=lambda m: m['review_status'] != 'reviewed'):
                best.setdefault(mapping['unit_id'], mapping)
            for unit_id, state in sorted(states.items(), key=lambda pair: pair[1]['updated_at'], reverse=True):
                if state['state'] == section and unit_id in units and unit_id in best:
                    result['items'].append(self.card(units[unit_id], best[unit_id], state))
            result['status'] = 'ok' if result['items'] else 'empty'
            return result
        if topic:
            primary, secondary = topic, set()
            result['basis'] = None
            result['selected_topic'] = topic
        elif not basis:
            return {**result, 'status': 'no_entries'}
        elif analysis.get('status') != 'complete' or not markers:
            return {**result, 'status': 'choose_topic'}
        else:
            # Historical analyses have scores only. New analyses store the vote winner.
            primary = analysis.get('primary_marker') or markers[0]['label']
            secondary = {m['label'] for m in markers} - {primary}
        candidates = []
        for mapping in mappings:
            unit = units.get(mapping['unit_id'])
            if not unit or unit['language'] != reading_language or mapping['primary_marker'] != primary:
                continue
            if not set(mapping['secondary_markers']).issubset(secondary):
                continue
            if mapping['unit_id'] in states:  # Saved, read and dismissed are not re-suggested.
                continue
            candidates.append((unit, mapping))
        candidates.sort(key=lambda pair: (-bool(pair[1]['secondary_markers']),
                                         -pair[1]['relevance_grade'], pair[0]['unit_id']))
        unique, seen = [], set()
        for pair in candidates:
            if pair[0]['unit_id'] not in seen:
                seen.add(pair[0]['unit_id'])
                unique.append(pair)
        # Diversify only within the same relevance tier; pair matches stay first.
        chosen, sources = [], set()
        while unique and len(chosen) < 3:
            tier = (bool(unique[0][1]['secondary_markers']), unique[0][1]['relevance_grade'])
            index = next((i for i, pair in enumerate(unique)
                          if (bool(pair[1]['secondary_markers']), pair[1]['relevance_grade']) == tier
                          and pair[0]['source_id'] not in sources), 0)
            pair = unique.pop(index)
            chosen.append(pair)
            sources.add(pair[0]['source_id'])
        result['items'] = [self.card(unit, mapping) for unit, mapping in chosen]
        result['status'] = 'ok' if result['items'] else 'empty'
        return result

    def change_state(self, user_id, unit_id, action):
        if action.reason is not None and action.state != 'dismissed':
            raise HTTPException(422, 'Feedback reasons only apply to dismissed materials.')
        if action.state != 'none':
            catalog = self.catalog()
            if catalog is None:
                raise HTTPException(503, 'Reading catalogue is temporarily unavailable.')
            units, mappings, _ = catalog
            if unit_id not in units or not any(m['unit_id'] == unit_id for m in mappings):
                raise HTTPException(404, 'Material not available.')
        with self.database.connect() as conn:
            if action.state == 'none':
                conn.execute('DELETE FROM reading_states WHERE user_id=? AND unit_id=?', (user_id, unit_id))
            else:
                conn.execute('''INSERT INTO reading_states(user_id,unit_id,state,reason,updated_at)
                    VALUES (?,?,?,?,?) ON CONFLICT(user_id,unit_id) DO UPDATE SET
                    state=excluded.state, reason=excluded.reason, updated_at=excluded.updated_at''',
                    (user_id, unit_id, action.state, action.reason, datetime.now(timezone.utc).isoformat()))
        return {'unit_id': unit_id, 'state': None if action.state == 'none' else action.state}


def install_literature(app, database, current_user, catalog_path=None):
    service = Literature(database, catalog_path)
    app.state.literature = service

    @app.get('/api/reading/catalog')
    def library(user: dict = Depends(current_user)):
        return service.library(user['id'])

    @app.get('/api/reading')
    def reading(section: Literal['recommended', 'saved', 'read'] = 'recommended',
                entry_id: str | None = Query(None, max_length=100),
                topic: str | None = Query(None, max_length=80), preview: bool = False,
                user: dict = Depends(current_user)):
        return service.collection(user['id'], section, entry_id, topic, preview)

    @app.put('/api/reading/{unit_id}/state')
    def update_reading(unit_id: str, payload: ReadingAction, user: dict = Depends(current_user)):
        return service.change_state(user['id'], unit_id, payload)
