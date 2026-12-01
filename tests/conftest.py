from datetime import date, datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest


def pytest_addoption(parser):
    parser.addoption('--no-persist-entries', action='store_true', help='Do not copy test journal writes to the local demonstration account')


@pytest.fixture(scope='session')
def journal_test_history(request):
    history = []
    yield history
    if request.config.getoption('--no-persist-entries') or not history:
        return
    base = os.getenv('STILL_TEST_SITE', 'http://127.0.0.1:8000').rstrip('/')
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost'} or parsed.path not in {'', '/'}:
        pytest.fail('STILL_TEST_SITE must point to the local application.')
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(path, data=None, method=None):
        encoded = json.dumps(data, ensure_ascii=False).encode('utf-8') if data is not None else None
        req = urllib.request.Request(base + '/api' + path, data=encoded, method=method,
            headers={'Content-Type': 'application/json', 'X-Still-Client': 'web'})
        with opener.open(req, timeout=120) as response:
            raw = response.read()
            return json.loads(raw) if raw else None

    # Failure is visible: never silently claim that demonstration data was saved.
    deadline = time.monotonic() + 45
    while True:
        try:
            status = call('/status')
            break
        except urllib.error.URLError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)
    if not status['model_ready']:
        pytest.fail('The local model is unavailable; start the site or use --no-persist-entries.')
    path = Path(__file__).resolve().parents[1] / "credentials/demo-account.json"
    if not path.is_file():
        pytest.fail("Set up credentials/demo-account.json as described in README.md or use --no-persist-entries.")
    credentials = json.loads(path.read_text(encoding="utf-8"))
    try:
        call('/auth/login', credentials)
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise
        call('/auth/register', credentials)
    run = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:4]
    try:
        call('/preferences', {'ui_language': 'uk'}, 'PUT')
        for index, (test_name, record) in enumerate(history):
            payload = {key: record.get(key) for key in ('content', 'topic')}
            payload['title'] = record['title']
            payload['entry_date'] = (date.today() - timedelta(days=index % 7)).isoformat()
            saved = call('/entries', payload)
            assert saved['content'] == record['content']
            assert saved['analysis']['status'] in {'complete', 'uncertain'}
            assert call('/entries/' + saved['id'])['content'] == record['content']
        terminal = request.config.pluginmanager.getplugin('terminalreporter')
        if terminal:
            terminal.write_line(f'Kept {len(history)} journal snapshots on {base} (run {run}).')
    finally:
        call('/auth/logout', {}, 'POST')


@pytest.fixture(autouse=True)
def retain_successful_journal_writes(monkeypatch, request, journal_test_history):
    original = TestClient.request

    def observed(client, method, url, *args, **kwargs):
        response = original(client, method, url, *args, **kwargs)
        path = urllib.parse.urlparse(str(url)).path.rstrip('/')
        if method.upper() in {'POST', 'PUT'} and (path == '/api/entries' or path.startswith('/api/entries/')) and response.status_code in {200, 201}:
            record = response.json()
            if all(key in record for key in ('id', 'content', 'title', 'entry_date')):
                journal_test_history.append((request.node.nodeid, record))
        return response

    monkeypatch.setattr(TestClient, 'request', observed)
