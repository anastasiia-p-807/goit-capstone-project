from pathlib import Path
import sqlite3
import sys

from fastapi.testclient import TestClient
import pytest

from backend.main import create_app

PROJECT = Path(__file__).resolve().parents[2]


@pytest.fixture
def catalog(tmp_path):
    # Seed is kept in the two requested root files; no copied production fixtures.
    sys.path.insert(0, str(PROJECT))
    try:
        import seed_literature_database as seed
        path = tmp_path / 'literature.sqlite3'
        seed.seed_database(path)
        import seed_literature_database_uk as ukrainian
        ukrainian.seed_database(path)
    finally:
        sys.path.remove(str(PROJECT))
    return path


@pytest.fixture
def client(tmp_path, catalog):
    app = create_app(tmp_path / 'journal.sqlite3', tmp_path / 'missing-model', catalog)
    with TestClient(app) as client:
        client.headers['X-Still-Client'] = 'web'
        assert client.post('/api/auth/register', json={
            'username': 'reader', 'password': 'test-password-123'}).status_code == 201
        yield client


def save(client, labels=('anxiety', 'stress_overload'), **overrides):
    client.app.state.model.predict = lambda _: {
        'status': 'complete' if labels else 'uncertain', 'model_version': 'test',
        'markers': [{'label': label, 'score': 0.9 - index * 0.1} for index, label in enumerate(labels)],
        'threshold': 0.5,
    }
    response = client.post('/api/entries', json={
        'title': 'Вечір перед презентацією', 'content': 'Завтра презентуватиму проєкт команді. Я підготувався, але все одно хвилююся і повертаюся до думки, що щось піде не так. Через велику кількість справ відчуваю напруження. Хочу навчитися спокійніше ставитися до себе.', 'entry_date': '2026-11-10', **overrides})
    assert response.status_code == 201
    return response.json()


def review(catalog):
    with sqlite3.connect(catalog) as connection:
        connection.execute("UPDATE recommendation_mappings SET review_status='reviewed'")


def test_drafts_are_available_in_regular_recommendations(client, catalog):
    with sqlite3.connect(catalog) as connection:
        connection.execute("UPDATE sources SET review_status='draft' WHERE language='uk'")
    saved = save(client)
    result = client.get('/api/reading', params={'entry_id': saved['id']}).json()
    assert result['preview'] is False and result['basis']['entry_id'] == saved['id']
    assert result['items'] and all(i['review_status'] == 'draft' for i in result['items'])
    preview = client.get('/api/reading?preview=true&topic=anxiety').json()
    assert preview['preview'] is True and preview['basis'] is None
    assert preview['items'] and all(i['review_status'] == 'draft' for i in preview['items'])
    assert client.get('/api/reading?preview=true').status_code == 422
    assert client.get('/api/reading', params={'preview': 'true', 'topic': 'anxiety', 'entry_id': saved['id']}).status_code == 422
    unit = result['items'][0]['unit_id']
    assert client.put(f'/api/reading/{unit}/state', json={'state': 'saved'}).status_code == 200
    assert client.get('/api/reading?section=saved').json()['items'][0]['review_status'] == 'draft'


def test_matching_rank_dedup_and_reading_lifecycle(client, catalog):
    review(catalog)
    saved = save(client)
    result = client.get('/api/reading').json()
    assert result['basis']['entry_id'] == saved['id']
    items = result['items']
    assert len(items) == 3 and len({i['unit_id'] for i in items}) == 3
    assert 'anxiety_phobia_uk_2024_ch04' in {i['unit_id'] for i in items}
    unit = items[0]['unit_id']
    assert client.put(f'/api/reading/{unit}/state', json={'state': 'saved'}).status_code == 200
    assert unit not in {i['unit_id'] for i in client.get('/api/reading').json()['items']}
    assert client.get('/api/reading?section=saved').json()['items'][0]['unit_id'] == unit
    client.put(f'/api/reading/{unit}/state', json={'state': 'read'})
    assert client.get('/api/reading?section=saved').json()['items'] == []
    assert client.get('/api/reading?section=read').json()['items'][0]['unit_id'] == unit
    client.put(f'/api/reading/{unit}/state', json={'state': 'none'})
    assert client.get('/api/reading?section=read').json()['items'] == []
    assert client.put(f'/api/reading/{unit}/state', json={'state': 'dismissed', 'reason': 'not_my_topic'}).status_code == 200
    assert unit not in {i['unit_id'] for i in client.get('/api/reading').json()['items']}
    assert client.get('/api/entries/' + saved['id']).json()['analysis'] == saved['analysis']


def test_reading_uses_vote_winner_over_highest_score(client, catalog):
    review(catalog)
    client.app.state.model.predict = lambda _: {
        'status': 'complete', 'primary_marker': 'anxiety',
        'markers': [{'label': 'anxiety', 'score': 0.7}, {'label': 'stress_overload', 'score': 0.99}],
    }
    saved = client.post('/api/entries', json={'content': 'Довгий день.', 'entry_date': '2026-11-10'}).json()
    items = client.get('/api/reading', params={'entry_id': saved['id']}).json()['items']
    assert 'anxiety_phobia_uk_2024_ch04' in {item['unit_id'] for item in items}


def test_privacy_ownership_and_persistence(client, catalog):
    review(catalog)
    first = save(client)
    unit = client.get('/api/reading').json()['items'][0]['unit_id']
    client.put(f'/api/reading/{unit}/state', json={'state': 'saved'})
    client.post('/api/auth/logout')
    assert client.get('/api/reading').status_code == 401
    assert client.put(f'/api/reading/{unit}/state', json={'state': 'read'}).status_code == 401
    client.post('/api/auth/register', json={'username': 'another', 'password': 'test-password-123'})
    assert client.get('/api/reading?section=saved').json()['items'] == []
    assert client.get('/api/reading', params={'entry_id': first['id']}).status_code == 404
    client.put(f'/api/reading/{unit}/state', json={'state': 'read'})
    client.post('/api/auth/logout')
    client.post('/api/auth/login', json={'username': 'reader', 'password': 'test-password-123'})
    assert client.get('/api/reading?section=saved').json()['items'][0]['unit_id'] == unit
    assert client.get('/api/reading?section=read').json()['items'] == []
    client.delete('/api/entries/' + first['id'])
    assert client.get('/api/reading?section=saved').json()['items'][0]['unit_id'] == unit


def test_support_uncertainty_missing_catalog_and_validation(client, catalog):
    assert client.get('/api/reading').json()['status'] == 'no_entries'
    save(client, labels=())
    assert client.get('/api/reading').json()['status'] == 'choose_topic'
    save(client, labels=('anxiety', 'suicidal_ideation'))
    response = client.get('/api/reading?topic=positive_mood').json()
    assert response['status'] == 'support' and response['items'] == []
    # Support route does not depend on the catalog being available.
    client.app.state.literature.path = catalog.parent / 'absent.sqlite3'
    assert client.get('/api/reading').json()['status'] == 'support'
    saved = save(client)
    assert client.get('/api/reading').json()['status'] == 'catalog_unavailable'
    assert client.get('/api/entries/' + saved['id']).status_code == 200
    client.app.state.literature.path = catalog
    assert client.get('/api/reading?topic=not_a_marker').status_code == 422
    assert client.put('/api/reading/missing/state', json={'state': 'saved'}).status_code == 404
    assert client.put('/api/reading/missing/state', json={'state': 'anything'}).status_code == 422
    assert client.put('/api/reading/missing/state', json={'state': 'read', 'reason': 'other'}).status_code == 422


def test_latest_edit_and_review_withdrawal(client, catalog):
    review(catalog)
    first = save(client)
    second = save(client, entry_date='2026-10-01')
    assert client.get('/api/reading').json()['basis']['entry_id'] == second['id']
    client.put('/api/entries/' + first['id'], json={
        'title': 'Edited', 'content': first['content'], 'entry_date': first['entry_date']})
    assert client.get('/api/reading').json()['basis']['entry_id'] == first['id']
    unit = client.get('/api/reading').json()['items'][0]['unit_id']
    client.put(f'/api/reading/{unit}/state', json={'state': 'saved'})
    with sqlite3.connect(catalog) as connection:
        connection.execute("UPDATE recommendation_mappings SET review_status='rejected' WHERE unit_id=?", (unit,))
    assert client.get('/api/reading?section=saved').json()['items'] == []
    assert client.put(f'/api/reading/{unit}/state', json={'state': 'read'}).status_code == 404


def test_language_preferences_and_filtering(client, catalog):
    review(catalog)
    saved = save(client)
    defaults = {'ui_language': 'en', 'reading_language': 'uk', 'training_consent': None}
    assert client.get('/api/preferences').json() == defaults
    ukrainian = client.get('/api/reading').json()['items']
    assert ukrainian and all(item['language'] == 'uk' for item in ukrainian)
    assert client.put('/api/preferences', json={'ui_language': 'uk'}).status_code == 200
    assert client.get('/api/reading').json()['items'] == ukrainian
    assert client.put('/api/preferences', json={'reading_language': 'en'}).status_code == 422
    assert client.put('/api/preferences', json={'reading_language': 'ru'}).status_code == 422
    assert client.get('/api/reading').json()['items'] == ukrainian
    assert client.get('/api/entries/' + saved['id']).json()['recommendations'] == []
    assert client.put('/api/preferences', json={'user_id': 'another-user'}).status_code == 422
    client.post('/api/auth/logout')
    assert client.get('/api/preferences').status_code == 401
    client.post('/api/auth/register', json={'username': 'different_reader', 'password': 'test-password-123'})
    assert client.get('/api/preferences').json() == defaults
    client.post('/api/auth/logout')
    client.post('/api/auth/login', json={'username': 'reader', 'password': 'test-password-123'})
    assert client.get('/api/preferences').json() == {**defaults, 'ui_language': 'uk'}


def test_reading_language_has_no_silent_fallback(client, catalog):
    with sqlite3.connect(catalog) as conn:
        conn.execute("UPDATE sources SET review_status='excluded' WHERE language='uk'")
    result = client.get('/api/reading?preview=true&topic=anxiety').json()
    assert result['items'] == [] and result['reading_language'] == 'uk'


def test_existing_english_preferences_migrate(tmp_path):
    path = tmp_path / 'existing.sqlite3'
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE user_preferences(user_id TEXT PRIMARY KEY, ui_language TEXT, reading_language TEXT DEFAULT 'en')")
        conn.execute("INSERT INTO user_preferences VALUES ('existing','en','en')")
    create_app(path, tmp_path / 'missing-model')
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT ui_language,reading_language,training_consent FROM user_preferences WHERE user_id='existing'").fetchone() == ('en','uk',None)


def test_library_shows_ukrainian_books_without_recommendation_review(client, catalog):
    result = client.get('/api/reading/catalog').json()
    assert result['language'] == 'uk'
    assert len(result['items']) == 4
    assert sum(len(book['units']) for book in result['items']) == 30
    assert all(book['language'] == 'uk' and book['units'] for book in result['items'])
    # Browsing a book does not promote editorial marker mappings.
    with sqlite3.connect(catalog) as conn:
        assert conn.execute("SELECT count(*) FROM recommendation_mappings WHERE review_status!='draft'").fetchone()[0] == 0
        conn.execute("UPDATE sources SET review_status='excluded' WHERE language='uk'")
    assert client.get('/api/reading/catalog').json()['items'] == []
    client.post('/api/auth/logout')
    assert client.get('/api/reading/catalog').status_code == 401
