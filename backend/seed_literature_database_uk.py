"""Українські видання перевірено 2026-11-10; запуск: python -m backend.seed_literature_database_uk.

--db ШЛЯХ задає каталог; --check перевіряє набір без запису.
Залежності: два файли create_literature_database.py і seed_literature_database.py поруч.
Чотири підтверджені переклади з п'яти початкових книг. П'ятий НЕ вигадано.
Тематичні позначки — авторські описи, не дослівні заголовки видання.
Відповідності маркерам залишаються draft до змістового рецензування.
Повторний запуск не перезаписує ручні зміни.
"""
import argparse
from pathlib import Path
from .create_literature_database import DEFAULT_DB, connect, create_schema, encode_list, validate_catalog
from .seed_literature_database import MARKERS, build_records as original_records, insert_rows

EDITIONS = {
    'mind_over_mood_2015': {
        'id': 'mind_over_mood_uk_2024', 'title': 'Розум керує настроєм. Як покращити своє самопочуття, змінивши спосіб мислення',
        'authors': ['Денніс Грінбергер', 'Крістін А. Падескі'], 'year': 2024,
        'url': 'https://vrb.com.ua/storage/pdf/40RECqOZq8rxxf8whoLh48BVwv4Da4zAITbDUlV5.pdf',
        'toc': 'https://diamail.com.ua/book/10200.html',
        'pages': {4:55, 5:65, 9:133, 12:197, 13:237, 14:267, 15:307, 16:339},
        'note': 'Українське оглавлення містить 16 розділів; нумерацію обраних тем звірено з другим англійським виданням.'},
    'anxiety_phobia_2020': {
        'id': 'anxiety_phobia_uk_2024', 'title': 'Тривога і фобія. Робочий зошит (7-ме видання)',
        'authors': ['Едмунд Дж. Борн'], 'year': 2024,
        'url': 'https://vrb.com.ua/storage/pdf/SsKhEXkAxY8Y2OxhcSjNZ7NwaGWMooKe9S49R4pI.pdf',
        'toc': 'https://vrb.com.ua/storage/pdf/SsKhEXkAxY8Y2OxhcSjNZ7NwaGWMooKe9S49R4pI.pdf',
        'pages': {4:119, 8:236, 9:269, 10:290, 13:351, 14:370, 19:522},
        'note': 'Переглянуто українське оглавлення у видавничому уривку: 21 розділ; відповідні теми та номери збігаються.'},
    'self_compassion_2018': {
        'id': 'self_compassion_uk_2025', 'title': 'Усвідомлене співчуття до себе. Робочий зошит',
        'authors': ['Крістін Нефф', 'Крістофер Гермер'], 'year': 2025,
        'url': 'https://vrb.com.ua/storage/pdf/GAcH4JNB4ei3u8lVvR6QO2uIp1OZyTF8wiY92QUE.pdf',
        'toc': 'https://vrb.com.ua/storage/pdf/GAcH4JNB4ei3u8lVvR6QO2uIp1OZyTF8wiY92QUE.pdf',
        'pages': {10:121, 11:134, 15:188, 16:197, 18:224, 20:248, 22:275, 23:285},
        'note': 'Переглянуто сторінки 11–12 українського оглавлення у видавничому уривку: 24 розділи; обрані теми звірено.'},
    'feeling_good_1999': {
        'id': 'feeling_good_uk_2020', 'title': 'Почувайся добре. Нова терапія настрою',
        'authors': ['Девід Бернс'], 'year': 2020,
        'url': 'https://nashformat.ua/reader/44417',
        'toc': 'https://nashformat.ua/reader/44417',
        'pages': {3:None, 5:None, 6:None, 7:None, 9:None, 12:None, 14:None},
        'note': 'Українське оглавлення: 20 розділів, вступ до виправленого видання 1999 року. Номери звірено; сторінки не вказано у джерелі.'},
}
UNCONFIRMED = {
    'mindful_depression_2024': 'Український переклад саме The Mindful Way through Depression не підтверджено. '
    'Вихід із депресії. Робочий зошит — інша книга; україномовна сторінка магазину не доводить мову видання. '
    'Записи sources/reading_units/mappings для непідтвердженого перекладу не створюються.'
}


def build_records():
    originals, old_units, old_mappings = original_records()
    sources, units, mappings = [], [], []
    for old in originals:
        if old['source_id'] not in EDITIONS:
            continue
        edition = EDITIONS[old['source_id']]
        sources.append({**old, 'source_id': edition['id'], 'title': edition['title'],
            'authors': encode_list(edition['authors']), 'year': edition['year'], 'language': 'uk',
            'url': edition['url'], 'review_note': 'Бібліографію та оглавлення перевірено 2026-11-10. '
            + edition['note'] + '\nОглавлення: ' + edition['toc']
            + '\nПовний текст не рецензовано. Тематичні позначки авторські; відповідності маркерам — гіпотези.'})
        for unit in (u for u in old_units if u['source_id'] == old['source_id']):
            number = int(unit['chapter_number'])
            assert number in edition['pages'], 'Немає перевіреного локатора розділу'
            page = edition['pages'][number]
            locator = f'Розділ {number}' + (f', с. {page}' if page else ', сторінку не підтверджено') + '; ' + edition['toc']
            new_id = edition['id'] + f'_ch{number:02d}'
            units.append({**unit, 'unit_id': new_id, 'source_id': edition['id'], 'locator': locator})
            for mapping in (m for m in old_mappings if m['unit_id'] == unit['unit_id']):
                mappings.append({**mapping, 'mapping_id': mapping['mapping_id'].replace(unit['unit_id'], new_id, 1),
                    'unit_id': new_id, 'review_status': 'draft',
                    'evidence_locator': locator + ' Мову та підставу звірки наведено в docs/LITERATURE_MARKER_REVIEW_2026-11-19.md.'})
    assert len(sources) == 4 and len(units) == 30
    return sources, units, mappings


def seed_database(path=DEFAULT_DB):
    sources, units, mappings = build_records()
    with connect(path) as conn:
        create_schema(conn)
        conn.execute('BEGIN')
        before = conn.total_changes
        insert_rows(conn, 'markers', 'marker_id', [{'marker_id': key, 'name_uk': name,
            'description_uk': f'Текстовий маркер: {name.lower()}; не діагноз.'} for key, name in MARKERS.items()])
        for table, key, rows in [('sources','source_id',sources),('reading_units','unit_id',units),
                                  ('recommendation_mappings','mapping_id',mappings)]:
            insert_rows(conn, table, key, rows)
        validate_catalog(conn)
        return conn.total_changes - before


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    records = build_records()
    if not args.check:
        print('Додано записів:', seed_database(args.db))
    print('Джерел / розділів / відповідностей:', *(len(rows) for rows in records))
    for key, value in UNCONFIRMED.items():
        print(key, value)
