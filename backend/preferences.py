from typing import Literal
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, StrictBool


class PreferencesPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ui_language: Literal['en', 'uk'] | None = None
    reading_language: Literal['uk'] | None = None
    training_consent: StrictBool | None = None


def get_preferences(database, user_id):
    with database.connect() as conn:
        row = conn.execute('SELECT ui_language, training_consent FROM user_preferences WHERE user_id=?', (user_id,)).fetchone()
    consent = row['training_consent'] if row else None
    return {'ui_language': row['ui_language'] if row else 'en', 'reading_language': 'uk',
            'training_consent': None if consent is None else bool(consent)}


def install_preferences(app, database, current_user):
    with database.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('''CREATE TABLE IF NOT EXISTS user_preferences (
            user_id TEXT PRIMARY KEY REFERENCES users(id),
            ui_language TEXT NOT NULL DEFAULT 'en' CHECK(ui_language IN ('en','uk')),
            reading_language TEXT NOT NULL DEFAULT 'uk' CHECK(reading_language = 'uk')
        )''')
        columns = {row['name'] for row in conn.execute('PRAGMA table_info(user_preferences)')}
        if 'training_consent' not in columns:
            conn.execute('''ALTER TABLE user_preferences ADD COLUMN training_consent INTEGER
                            CHECK(training_consent IN (0, 1))''')
        # Existing accounts may still have the former English reading preference.
        conn.execute("UPDATE user_preferences SET reading_language='uk' WHERE reading_language!='uk'")

    @app.get('/api/preferences')
    def preferences(user: dict = Depends(current_user)):
        return get_preferences(database, user['id'])

    @app.put('/api/preferences')
    def update_preferences(payload: PreferencesPatch, user: dict = Depends(current_user)):
        with database.connect() as conn:
            conn.execute("INSERT INTO user_preferences(user_id,reading_language) VALUES (?,'uk') ON CONFLICT DO NOTHING", (user['id'],))
            for key, value in payload.model_dump(exclude_none=True).items():
                conn.execute(f'UPDATE user_preferences SET {key}=? WHERE user_id=?', (value, user['id']))
        return get_preferences(database, user['id'])
