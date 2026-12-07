"""П'ять популярних книг: джерела, огляд усіх глав та початкова розмітка.

Запуск із папки CapstoneProject (Python 3.11+, без сторонніх залежностей):
    python -m backend.seed_literature_database
    python -m backend.seed_literature_database --db data/literature.sqlite3
    python -m backend.seed_literature_database --check
    python -m backend.seed_literature_database --self-test

Дата дослідження: 2026-11-10. Це обґрунтована добірка, не світовий топ-5.
Перевірено повні оглавлення 5 конкретних англомовних версій (92 глави),
описи видавців та дослідження. Повні тексти ВСІХ глав не прочитані:
розмітка за темами є гіпотезою й залишається draft для змістової перевірки.
reviewed у sources означає бібліографічну перевірку, не клінічне схвалення.
Докази ефективності методу не доводять ефективності кожної глави або нашого
алгоритму. Тиражі стосуються назви загалом, якщо джерело не уточнює версію.

CHAPTER_TOPICS — власні короткі українські тематичні позначки ВСІХ
нумерованих глав, не цитати та не офіційні переклади заголовків.
SELECTED — глави, включені до reading_units; інші залишено в огляді коду.
Кожна відповідність задана явно, без декартового множення маркерів.
Сторінки, час читання, складність і передумови не вигадуються.
Розділи про препарати та кризові стани не включені до звичайної видачі.

Повторне наповнення зберігає існуючі записи й ручні правки (DO NOTHING
лише при конфлікті первинного ключа). Інші конфлікти викликають rollback.
Імпорт модуля не створює БД. --check не змінює БД, --self-test працює
лише з тимчасовою БД. Ці файли не підключають каталог до вебінтерфейсу.
"""

import argparse
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .create_literature_database import (
    DEFAULT_DB, connect, create_schema, encode_list, validate_catalog,
)

MARKERS = {
    'neutral': 'Нейтральний стан',
    'positive_mood': 'Позитивний настрій',
    'situational_sadness': 'Ситуативний смуток',
    'anxiety': 'Тривога',
    'stress_overload': 'Стресове перевантаження',
    'irritability': 'Дратівливість',
    'loneliness': 'Самотність',
    'fatigue': 'Втома',
    'sleep_disturbance': 'Порушення сну',
    'appetite_change': 'Зміни апетиту',
    'concentration_difficulty': 'Труднощі з концентрацією',
    'low_motivation': 'Знижена мотивація',
    'anhedonia': 'Втрата задоволення',
    'social_withdrawal': 'Уникання соціальних контактів',
    'persistent_low_mood': 'Стійко знижений настрій',
    'hopelessness': 'Безнадійність',
    'passive_death_wish': 'Пасивне бажання смерті',
    'suicidal_ideation': 'Суїцидальні думки',
}

BOOKS = {
    'mind_over_mood_2015': {
        'title': 'Mind Over Mood: Second Edition',
        'authors': ['Dennis Greenberger', 'Christine A. Padesky'],
        'year': 2015,
        'url': 'https://www.guilford.com/excerpts/greenberger_ch1.pdf?t=1',
        'toc_url': 'https://www.guilford.com/books/Mind-Over-Mood/Greenberger-Padesky/9781462520428/contents',
        'popularity_url': 'https://mindovermood.com/',
        'popularity': 'За сайтом книги: 1,3 млн читачів MOM2; показник автора/видавця.',
        'evidence_url': 'https://pubmed.ncbi.nlm.nih.gov/15809408/',
        'evidence': 'РКД DeRubeis та ін. (2005): когнітивна терапія депресії; це доказ методу, не цього видання.',
        'version_note': 'Друге англомовне видання, 2015; 16 нумерованих глав.',
    },
    'anxiety_phobia_2020': {
        'title': 'The Anxiety and Phobia Workbook, Seventh Edition',
        'authors': ['Edmund J. Bourne'],
        'year': 2020,
        'url': 'https://api.pageplace.de/preview/DT0400.9781684034840_A49428702/preview-9781684034840_A49428702.pdf',
        'toc_url': 'https://api.pageplace.de/preview/DT0400.9781684034840_A49428702/preview-9781684034840_A49428702.pdf',
        'popularity_url': 'https://www.newharbinger.com/9781648485596/the-anxiety-and-phobia-workbook/',
        'popularity': 'Видавець повідомляє понад 1,4 млн проданих примірників назви; не лише сьомого видання.',
        'evidence_url': 'https://pubmed.ncbi.nlm.nih.gov/8370856/',
        'evidence': 'РКД Borkovec і Costello (1993): КПТ та прикладна релаксація при генералізованій тривозі. Не випробування книги.',
        'version_note': 'Сьоме англомовне видання, 2020; 21 глава. Восьме існує, але його нумерацію тут не використано.',
    },
    'mindful_depression_2024': {
        'title': 'The Mindful Way through Depression: Second Edition',
        'authors': ['Mark Williams', 'John Teasdale', 'Zindel Segal', 'Jon Kabat-Zinn'],
        'year': 2024,
        'url': 'https://www.guilford.com/excerpts/williams3_ch2.pdf?t=1',
        'toc_url': 'https://www.guilford.com/books/The-Mindful-Way-through-Depression/Williams-Teasdale-Segal-Kabat-Zinn/9781462553921/contents',
        'popularity_url': 'https://www.guilford.com/books/The-Mindful-Way-through-Depression/Williams-Teasdale-Segal-Kabat-Zinn/9781462553921/contents',
        'popularity': 'Видавець: понад 475 тис. примірників у друці; не встановлено частку другого видання.',
        'evidence_url': 'https://pubmed.ncbi.nlm.nih.gov/10965637/',
        'evidence': 'РКД Teasdale та ін. (2000): групова MBCT для запобігання рецидивам депресії. Не самостійне читання книги 2024 року.',
        'version_note': 'Друге англомовне видання, 2024; 11 нумерованих глав.',
    },
    'self_compassion_2018': {
        'title': 'The Mindful Self-Compassion Workbook',
        'authors': ['Kristin Neff', 'Christopher Germer'],
        'year': 2018,
        'url': 'https://www.guilford.com/add/neff_germer_chapter3.pdf?t=1',
        'toc_url': 'https://www.guilford.com/books/The-Mindful-Self-Compassion-Workbook/Neff-Germer/9781462526789/contents',
        'popularity_url': 'https://www.guilford.com/books/The-Mindful-Self-Compassion-Workbook/Neff-Germer/9781462526789/contents',
        'popularity': 'Видавець: понад 350 тис. примірників у друці.',
        'evidence_url': 'https://pubmed.ncbi.nlm.nih.gov/23070875/',
        'evidence': 'Neff і Germer (2013): пілот та РКД восьмитижневої програми MSC, 52 учасники у РКД. Не випробування workbook 2018 року.',
        'version_note': 'Англомовна книга, 2018; 24 нумеровані глави.',
    },
    'feeling_good_1999': {
        'title': 'Feeling Good: The New Mood Therapy',
        'authors': ['David D. Burns'],
        'year': 1999,
        'url': 'https://books.google.com/books/about/Feeling_Good.html?id=ZaqP5ylITGMC',
        'toc_url': 'https://openlibrary.org/works/OL16032535W/Feeling_good',
        'popularity_url': 'https://feelinggood.com/2024/07/31/406-do-you-have-a-self/',
        'popularity': 'Автор у публікації 2024 року повідомляє понад 5 млн проданих примірників саме Feeling Good.',
        'evidence_url': 'https://pubmed.ncbi.nlm.nih.gov/20803165/',
        'evidence': 'Naylor та ін. (2010): РКД бібліотерапії Feeling Good у первинній допомозі, 38 пацієнтів. Це пряме дослідження книги, не окремих глав.',
        'version_note': 'Переглянута англомовна версія 1999; 20 глав. Оглавлення перевірено за бібліотечним записом, не повним текстом.',
    },
}

# Повний огляд тем за оглавленнями. Ключ глави — її позиція (починаючи з 1).
# Вступи, примітки, додатки та аудіозаписи не є нумерованими главами.
CHAPTER_TOPICS = {
    'mind_over_mood_2015': (
        'Призначення посібника', 'Розуміння труднощів', 'Думки й переживання',
        'Визначення настрою', 'Особисті цілі', 'Ситуації та думки',
        'Автоматичні думки', 'Перевірка доказів', 'Збалансовані судження',
        'Дії та прийняття', 'Перевірка припущень', 'Переконання і вдячність',
        'Розуміння депресії', 'Розуміння тривоги', 'Гнів і провина',
        'Збереження змін',
    ),
    'anxiety_phobia_2020': (
        'Тривожні розлади', 'Причини тривоги', 'Комплексне відновлення',
        'Релаксація', 'Фізична активність', 'Панічні напади', 'Експозиція',
        'Внутрішній діалог', 'Помилкові переконання', 'Надмірні хвилювання',
        'Особистісні патерни', 'Специфічні фобії', 'Робота з почуттями',
        'Асертивність', 'Самооцінка', 'Харчування', 'Соматичні чинники',
        'Медикаменти', 'Медитація', 'Запобігання рецидивам', 'Особистий сенс',
    ),
    'mindful_depression_2024': (
        'Повторюваний смуток', 'Усвідомлення', 'Початок практики',
        'Увага до дихання', 'Вихід із румінацій', 'Контакт із почуттями',
        'Прийняття почуттів', 'Спостереження думок', 'Повсякденні паузи',
        'Повернення до життя', 'Цілісна програма',
    ),
    'self_compassion_2018': (
        'Сутність самоспівчуття', 'Хибні уявлення', 'Переваги самоспівчуття',
        'Фізіологія самокритики', 'Дві сторони самоспівчуття', 'Усвідомленість',
        'Послаблення опору', 'Складні реакції практики', 'Доброзичливість',
        'Доброта до себе', 'Мотивація без самокритики', 'Ставлення до тіла',
        'Етапи практики', 'Осмислене життя', 'Межі допомоги іншим',
        'Складні емоції', 'Переживання сорому', 'Взаємини',
        'Підтримка доглядальників', 'Гнів у взаєминах', 'Прощення',
        'Помічання доброго', 'Цінування себе', 'Подальша практика',
    ),
    'feeling_good_1999': (
        'Підхід до депресії', 'Оцінювання настрою', 'Мислення і настрій',
        'Самооцінка', 'Подолання бездіяльності', 'Реакція на критику',
        'Робота з гнівом', 'Почуття провини', 'Смуток і депресія',
        'Глибинні переконання', 'Потреба у схваленні', 'Залежність від любові',
        'Самоцінність і робота', 'Перфекціонізм', 'Кризова тематика',
        'Застосування підходу', 'Біологічні пояснення', 'Психіка і тіло',
        'Антидепресанти', 'Медикаментозний довідник',
    ),
}

# (номер глави, основні маркери для одиночних відповідностей,
#  явно вибрані напрямлені пари). Пари — гіпотези для подальшого рецензування.
SELECTED = {
    'mind_over_mood_2015': [
        (4, ['situational_sadness'], []),
        (5, ['low_motivation'], []),
        (9, ['anxiety', 'persistent_low_mood'], []),
        (12, ['positive_mood'], []),
        (13, ['persistent_low_mood', 'anhedonia'], [('persistent_low_mood', 'low_motivation')]),
        (14, ['anxiety'], []),
        (15, ['irritability'], []),
        (16, ['positive_mood'], []),
    ],
    'anxiety_phobia_2020': [
        (4, ['anxiety', 'stress_overload'], [('anxiety', 'stress_overload')]),
        (8, ['anxiety'], []),
        (9, ['anxiety'], []),
        (10, ['anxiety'], [('anxiety', 'concentration_difficulty')]),
        (13, ['anxiety', 'irritability'], [('anxiety', 'irritability')]),
        (14, ['anxiety'], []),
        (19, ['anxiety', 'stress_overload'], [('stress_overload', 'anxiety')]),
    ],
    'mindful_depression_2024': [
        (1, ['persistent_low_mood'], []),
        (4, ['concentration_difficulty'], []),
        (5, ['persistent_low_mood'], [('persistent_low_mood', 'fatigue')]),
        (7, ['situational_sadness'], []),
        (8, ['persistent_low_mood'], []),
        (9, ['stress_overload'], []),
        (10, ['persistent_low_mood', 'anhedonia'], []),
    ],
    'self_compassion_2018': [
        (10, ['situational_sadness'], []),
        (11, ['low_motivation'], []),
        (15, ['stress_overload'], []),
        (16, ['anxiety', 'situational_sadness'], []),
        (18, ['loneliness'], []),
        (20, ['irritability'], []),
        (22, ['positive_mood'], []),
        (23, ['positive_mood'], []),
    ],
    'feeling_good_1999': [
        (3, ['persistent_low_mood'], []),
        (5, ['low_motivation', 'anhedonia'], [('low_motivation', 'persistent_low_mood')]),
        (6, ['irritability', 'anxiety'], []),
        (7, ['irritability'], []),
        (9, ['situational_sadness'], []),
        (12, ['loneliness'], [('loneliness', 'persistent_low_mood')]),
        (14, ['anxiety'], []),
    ],
}

# Тематична звірка доступних фрагментів, 2026-11-19.
PROFILE_NOTES = {
    'mind_over_mood_2015': {
        4: 'Робочий аркуш 4.1 розрізняє ситуацію та настрій. Оцінювання інтенсивності доречне для смутку після конкретної події.',
        5: 'Письмове формулювання досяжної цілі та ознак поступу дає орієнтир, коли важко розпочати дію. Стійке пригнічення не є умовою вправи.',
        9: 'Перевірка автоматичної думки й побудова збалансованої альтернативи застосовні окремо до тривожних прогнозів і негативних оцінок при пригніченні.',
        12: 'Щоденник вдячності й добрі вчинки допомагають помічати позитивний досвід. Це ресурсна вправа для підтримання доброго настрою.',
        13: 'Щоденник активності відстежує задоволення і відчуття досягнення. Планування невеликих дій адресує також брак спонуки при пригніченні.',
        14: 'Розділ розбирає передчуття загрози, уникання та перевірку прогнозів. Для окремого пріоритету при одночасному перевантаженні підстав недостатньо.',
        15: 'Аркуш 15.3 пропонує оцінити інтенсивність роздратування і простежити думки під час конкретного епізоду.',
        16: 'План підтримання здобутих навичок включає заняття, що допомагають частіше переживати позитивні емоції після поліпшення.',
    },
    'anxiety_phobia_2020': {
        4: 'Дихальні вправи й розслаблення м’язів спрямовані на фізичне напруження при тривозі та накопиченому стресі.',
        8: 'Виявлення лякливого внутрішнього діалогу й заміна тривожних прогнозів безпосередньо стосуються тривоги.',
        9: 'Автор розбирає жорсткі припущення про необхідність успіху й схвалення, які підтримують тривожні оцінки.',
        10: 'У прикладі ланцюжок тривожних думок витісняє інші думки. Пара має сенс, коли хвилювання заважає переключитися на поточне завдання.',
        13: 'Розділ пояснює, як стримування почуттів посилює тривогу, і розбирає вираження гніву. За поєднання симптомів провідна тема посібника — тривога.',
        14: 'Вправи вчать висловити прохання або відмовити попри страх реакції іншої людини. Людина може регулярно спілкуватися й водночас боятися відмовити.',
        19: 'Автор описує медитацію для релаксації й роботи з повторюваними тривожними думками. Перевірено за фрагментом про медитацію та відсиланнями у розділах 3–4 сьомого видання.',
    },
    'mindful_depression_2024': {
        1: 'На прикладах повторного пригнічення автори описують, як знайомі реакції знову захоплюють повсякденне життя.',
        4: 'Практика полягає у помічанні відволікання та поверненні уваги до дихання. Тривога не є необхідним другим маркером.',
        5: 'На прикладі ранкової важкості автори показують, як виснаження та думки про брак сил підсилюють пригнічення. Румінація сама собою не встановлює труднощів концентрації.',
        7: 'Вправа пропонує помітити неприємне відчуття й дати йому місце. Ситуативний смуток є одним із доречних застосувань.',
        8: 'На прикладах повторного пригнічення негативну думку вчаться сприймати як психічну подію. Поєднання з тривогою не є окремою умовою вправи.',
        9: 'Коротку дихальну паузу застосовують у моменти тиску, перед автоматичною реакцією. Фокусування уваги є способом виконання вправи.',
        10: 'Розділ описує негнучкі рутини й відновлення контакту з досвідом при хронічному пригніченні. Тема повернення до приємних занять підтримує також профіль втрати задоволення.',
    },
    'self_compassion_2018': {
        10: 'Пошук адресованих собі доброзичливих фраз дає спосіб підтримати себе у важкий момент. Застосування до ситуативного смутку широке.',
        11: 'Вправа пропонує помітити внутрішнього критика й сформулювати підтримку для наступної спроби. Накопичений стрес не є окремою умовою.',
        15: 'Практика поєднує співчуття до іншого з увагою до власних потреб, коли допомога іншим виснажує.',
        16: 'Називання емоції та пом’якшення тілесного напруження застосовуються до різних переживань. Обов’язкове поєднання смутку з тривогою не обґрунтоване.',
        18: 'Тема — біль емоційного роз’єднання у стосунках. Переживати його можна під час активного контакту, тому уникання людей не дає підстав для окремого пріоритету.',
        20: 'Вправа розбирає гнів у конкретній взаємодії та незадоволену потребу за ним. Самотність не є обов’язковим супутником.',
        22: 'Вправа з помічанням і смакуванням приємних моментів дає ресурс для підтримання позитивного настрою.',
        23: 'Розпізнавання власних сильних сторін і вдячність собі доречні як ресурсна практика при позитивному настрої.',
    },
    'feeling_good_1999': {
        3: 'Розділ розбирає зв’язок автоматичних оцінок із пригніченим настроєм на прикладах когнітивних викривлень.',
        5: 'Планування малої дії й перевірка очікуваного задоволення допомагають розрізнити брак спонуки та втрату задоволення.',
        6: 'В одному епізоді критика викликає панічний прогноз, в інших розглянуто захисну реакцію на зауваження. Це два самостійні приводи звернутися до розділу.',
        7: 'Шкала реакцій на дрібні й значні провокації та аналіз гнівних думок прямо відповідають дратівливості.',
        9: 'Розділ розрізняє смуток після реальної втрати та тривале пригнічення, тож підходить для ситуативного смутку.',
        12: 'У прикладі Роберти страх залишитися самій та переконання про необхідність партнера пов’язані з пригніченим настроєм.',
        14: 'Вправа з навмисно недосконалим результатом перевіряє страх помилки й осуду. Самого високого стандарту недостатньо для висновку про перевантаження.',
    },
}

# Причини для невключених глав. Решта — контекст/підготовка, без достатньої
# специфічності для автоматичної рекомендації за нашими 18 маркерами.
EXCLUSION_NOTES = {
    ('anxiety_phobia_2020', 6): 'Паніка не є окремим маркером поточного класифікатора.',
    ('anxiety_phobia_2020', 7): 'Експозиційна робота потребує окремої оцінки придатності.',
    ('anxiety_phobia_2020', 12): 'Конкретні фобії не розрізняються класифікатором.',
    ('anxiety_phobia_2020', 16): 'Тема харчування не доводить відповідність appetite_change.',
    ('anxiety_phobia_2020', 17): 'Медичні причини не визначаються за текстовим маркером.',
    ('anxiety_phobia_2020', 18): 'Не включаємо добір медикаментів до літературної видачі.',
    ('self_compassion_2018', 12): 'Образ тіла не тотожний змінам апетиту.',
    ('self_compassion_2018', 19): 'Потрібен контекст догляду, якого немає в маркерах.',
    ('feeling_good_1999', 15): 'Кризовий сценарій не замінюється главою книги.',
    ('feeling_good_1999', 17): 'Історичні медичні пояснення не включені до видачі.',
    ('feeling_good_1999', 18): 'Потрібна окрема сучасна медична перевірка.',
    ('feeling_good_1999', 19): 'Медикаментозний матеріал 1999 року не включений.',
    ('feeling_good_1999', 20): 'Медикаментозний матеріал 1999 року не включений.',
}


def chapter_review():
    """92 рішення за оглавленням; не твердження про прочитання повних глав."""
    for book_id, topics in CHAPTER_TOPICS.items():
        chosen = {row[0] for row in SELECTED[book_id]}
        for number, topic in enumerate(topics, 1):
            selected = number in chosen
            yield {
                'source_id': book_id, 'chapter_number': number, 'topic_uk': topic,
                'selected': selected,
                'reason': 'Попередньо вибрано за темою; потрібна перевірка повної глави.' if selected
                else EXCLUSION_NOTES.get((book_id, number), 'Контекст або підготовка; відповідність маркерам не встановлено.'),
            }


def build_records():
    sources, units, mappings = [], [], []
    for book_id, book in BOOKS.items():
        sources.append({
            'source_id': book_id, 'source_type': 'book', 'title': book['title'],
            'authors': encode_list(book['authors']), 'year': book['year'],
            'language': 'en', 'url': book['url'], 'access_type': 'purchase',
            'review_status': 'reviewed',
            'review_note': '\n'.join([
                'Бібліографію перевірено 2026-11-10; повний текст усіх глав недоступний.',
                book['version_note'], book['popularity'], book['popularity_url'],
                book['evidence'], book['evidence_url'],
                'Оглавлення: ' + book['toc_url'],
                'Не рейтинг топ-5. Українські позначки глав є авторськими темами, не точними назвами.',
            ]),
        })
        for number, singles, pairs in SELECTED[book_id]:
            topic = CHAPTER_TOPICS[book_id][number - 1]
            unit_id = f'{book_id}_ch{number:02d}'
            locator = f"Chapter {number}; {book['version_note']} {book['toc_url']}"
            units.append({
                'unit_id': unit_id, 'source_id': book_id, 'unit_type': 'chapter',
                'title': f'Глава {number}: {topic} [тематична позначка]',
                'chapter_number': str(number), 'locator': locator,
                'summary': f'Тема за оглавленням: {topic.lower()}. Повний зміст потребує перевірки.',
                'topics': encode_list([topic]),
                'reading_goal': f'Ознайомитися з темою «{topic.lower()}»; придатність оцінити після читання.',
                'content_type': 'explanation', 'estimated_minutes': None,
                'difficulty': None, 'standalone': None, 'prerequisite_unit_ids': '[]',
            })
            profiles = [(primary, []) for primary in singles]
            profiles.extend((primary, [secondary]) for primary, secondary in pairs)
            for primary, secondary in profiles:
                secondary = sorted(secondary)
                mapping_id = unit_id + '__' + primary + ('__' + '__'.join(secondary) if secondary else '')
                profile_name = ' + '.join(MARKERS[m] for m in [primary, *secondary])
                mappings.append({
                    'mapping_id': mapping_id, 'unit_id': unit_id,
                    'primary_marker': primary, 'secondary_markers': encode_list(secondary),
                    'relevance_grade': 2,
                    'rationale': f'Профіль «{profile_name}». ' + PROFILE_NOTES[book_id][number],
                    'recommendation_reason': f'Матеріал для ознайомлення з темою «{topic.lower()}».',
                    'evidence_locator': locator + ' Звірка 2026-11-19: docs/LITERATURE_MARKER_REVIEW_2026-11-19.md',
                    'review_status': 'draft',
                })
    return sources, units, mappings


def validate_seed():
    if set(BOOKS) != set(CHAPTER_TOPICS) or set(BOOKS) != set(SELECTED):
        raise ValueError('Неповні джерела/оглавлення')
    if [len(CHAPTER_TOPICS[b]) for b in BOOKS] != [16, 21, 11, 24, 20]:
        raise ValueError('Невірна кількість глав у вибраних версіях')
    for book_id, entries in SELECTED.items():
        numbers = [entry[0] for entry in entries]
        if len(set(numbers)) != len(numbers) or any(n < 1 or n > len(CHAPTER_TOPICS[book_id]) for n in numbers):
            raise ValueError('Повтор або невірний номер глави')
        for _, singles, pairs in entries:
            for primary, secondary in [(p, None) for p in singles] + pairs:
                if primary not in MARKERS or (secondary is not None and secondary not in MARKERS):
                    raise ValueError('Невідомий маркер')
                if primary == secondary:
                    raise ValueError('Основний маркер повторено')
                if {primary, secondary} & {'passive_death_wish', 'suicidal_ideation'}:
                    raise ValueError('Кризовий профіль не належить звичайній видачі')
    sources, units, mappings = build_records()
    for records, key in ((sources, 'source_id'), (units, 'unit_id'), (mappings, 'mapping_id')):
        if len({r[key] for r in records}) != len(records):
            raise ValueError(f'Неунікальний {key}')
    return sources, units, mappings


def insert_rows(connection, table, primary_key, rows):
    if not rows:
        return
    columns = tuple(rows[0])
    sql = (f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) "
           f'ON CONFLICT({primary_key}) DO NOTHING')
    connection.executemany(sql, [tuple(row[c] for c in columns) for row in rows])


def seed_database(path=DEFAULT_DB):
    sources, units, mappings = validate_seed()
    with connect(path) as connection:
        create_schema(connection)
        connection.execute('BEGIN')
        before = connection.total_changes
        marker_rows = [{'marker_id': key, 'name_uk': name,
                        'description_uk': f'Текстовий маркер: {name.lower()}; не діагноз.'}
                       for key, name in MARKERS.items()]
        insert_rows(connection, 'markers', 'marker_id', marker_rows)
        insert_rows(connection, 'sources', 'source_id', sources)
        insert_rows(connection, 'reading_units', 'unit_id', units)
        insert_rows(connection, 'recommendation_mappings', 'mapping_id', mappings)
        validate_catalog(connection)
        added = connection.total_changes - before
    return added


@contextmanager
def test_database_path():
    # Явний файл у workspace: Windows sandbox може обмежувати системний TEMP.
    directory = DEFAULT_DB.parent
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'literature-test-{uuid4().hex}.sqlite3'
    try:
        yield path
    finally:
        for suffix in ('', '-journal', '-wal', '-shm'):
            candidate = Path(str(path) + suffix)
            if candidate.parent.resolve() != directory.resolve():
                raise ValueError('Тестовий файл поза workspace')
            candidate.unlink(missing_ok=True)


def self_test():
    """Перевірки цілісності, повторного запуску і збереження ручної роботи."""
    with test_database_path() as path:
        assert seed_database(path) > 0
        with connect(path) as connection:
            counts = {t: connection.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
                      for t in ('sources', 'reading_units', 'recommendation_mappings', 'markers')}
            expected = build_records()
            assert counts == dict(zip(counts, (5, len(expected[1]), len(expected[2]), 18)))
            connection.execute("UPDATE sources SET review_note='Ручна примітка' WHERE source_id='mind_over_mood_2015'")
            connection.execute('CREATE TABLE unrelated (value TEXT)')
            connection.execute("INSERT INTO unrelated VALUES ('Особисті дані')")
        assert seed_database(path) == 0
        with connect(path) as connection:
            assert connection.execute("SELECT review_note FROM sources WHERE source_id='mind_over_mood_2015'").fetchone()[0] == 'Ручна примітка'
            assert connection.execute('SELECT value FROM unrelated').fetchone()[0] == 'Особисті дані'
            sample = dict(connection.execute('SELECT * FROM recommendation_mappings LIMIT 1').fetchone())
            bad_rows = [
                {'unit_id': 'absent'}, {'primary_marker': 'absent'},
                {'secondary_markers': '["absent"]'},
                {'secondary_markers': encode_list([sample['primary_marker']])},
                {'secondary_markers': '["anxiety","anxiety"]'},
                {'secondary_markers': '["stress_overload","anxiety"]'},
                {'secondary_markers': '{}'}, {'relevance_grade': 4},
                {},  # той самий профіль під іншим ID
            ]
            for index, changes in enumerate(bad_rows):
                candidate = {**sample, 'mapping_id': f'invalid_{index}', **changes}
                try:
                    insert_rows(connection, 'recommendation_mappings', 'mapping_id', [candidate])
                except sqlite3.IntegrityError:
                    pass
                else:
                    raise AssertionError(f'Прийнято некоректний запис: {changes}')
            assert connection.execute("SELECT count(*) FROM recommendation_mappings WHERE review_status!='draft'").fetchone()[0] == 0
            validate_catalog(connection)
            # Валідація передумов має виявляти цикл, а rollback — відновлювати стан.
            unit = sample['unit_id']
            connection.execute('SAVEPOINT cycle_test')
            connection.execute('UPDATE reading_units SET prerequisite_unit_ids=? WHERE unit_id=?', (encode_list([unit]), unit))
            try:
                validate_catalog(connection)
            except ValueError:
                pass
            else:
                raise AssertionError('Цикл не виявлено')
            connection.execute('ROLLBACK TO cycle_test')
            connection.execute('RELEASE cycle_test')
            validate_catalog(connection)
            assert connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    print('SELF-TEST OK: повторний запуск, ручні правки, FK, мітки, дублікати, цикл, integrity_check.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true', help='Перевірити дані та показати огляд 92 глав без запису БД')
    modes.add_argument('--self-test', action='store_true', help='Ізольовані тести у тимчасовій БД')
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    sources, units, mappings = validate_seed()
    if args.check:
        for row in chapter_review():
            print(f"{row['source_id']} | {row['chapter_number']:02d} | {row['topic_uk']} | {row['reason']}")
    else:
        added = seed_database(args.db)
        print(f'БД: {args.db.resolve()}; додано записів: {added}')
    print(f'Набір: {len(sources)} книг; 92 глави в огляді; {len(units)} відібраних глав; {len(mappings)} відповідностей.')
    pairs = sum(bool(json.loads(m['secondary_markers'])) for m in mappings)
    print(f'Одиночних відповідностей: {len(mappings) - pairs}; поєднань: {pairs}; статус розмітки: draft.')
    covered = Counter(m['primary_marker'] for m in mappings)
    print('Основні маркери без відповідностей:', ', '.join(m for m in MARKERS if m not in covered))
    print('Повні тексти всіх глав не прочитані. Потрібна змістова перевірка розмітки; клінічна якість не вимірювалася.')


if __name__ == '__main__':
    main()
