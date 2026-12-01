import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { api } from './api';
import { locale, t as tr } from './interfaceLanguage';

const labels = ['Very low', 'Low', 'Okay', 'Good', 'Very good'];
const moodOrder = [5, 4, 3, 2, 1];
type CheckIn = { date: string; mood: number };

export function localDate(day = new Date()) {
  return [day.getFullYear(), day.getMonth() + 1, day.getDate()]
    .map((part, i) => String(part).padStart(i === 0 ? 4 : 2, '0')).join('-');
}

function MoodFace({ value }: { value: number }) {
  const mouths = [
    'M8 24 Q16 12 24 24',
    'M9 22 Q16 16 23 22',
    'M9 21 H23',
    'M8 18 Q16 27 24 18',
    'M8 18 H24 Q23 27 16 27 Q9 27 8 18 Z',
  ];
  return <span className="mood-face" aria-hidden="true">
    <svg viewBox="0 0 32 32" focusable="false">
      <circle cx="10" cy="11" r="1.5" fill="currentColor" />
      <circle cx="22" cy="11" r="1.5" fill="currentColor" />
      <path d={mouths[value - 1]} stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" fill={value === 5 ? 'currentColor' : 'none'} />
    </svg>
  </span>;
}

export function MoodCalendar() {
  const [today, setToday] = useState(localDate);
  const todayMonth = today.slice(0, 7);
  const [month, setMonth] = useState(todayMonth);
  const [checkIns, setCheckIns] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedDate, setSavedDate] = useState('');
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const refreshToday = () => setToday(localDate());
    const timer = window.setInterval(refreshToday, 30_000);
    window.addEventListener('focus', refreshToday);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', refreshToday);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoadError(false);
    api<{ items: CheckIn[] }>('/moods', { signal: controller.signal })
      .then(({ items }) => setCheckIns(Object.fromEntries(items.map(item => [item.date, item.mood]))))
      .catch(() => { if (!controller.signal.aborted) setLoadError(true); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [revision]);

  async function saveMood(mood: number) {
    const now = new Date();
    setToday(localDate(now));
    setSaving(true);
    setSaveError(false);
    setSavedDate('');
    try {
      const saved = await api<CheckIn>('/moods/today', {
        method: 'PUT',
        body: JSON.stringify({ mood, utc_offset_minutes: -now.getTimezoneOffset() }),
      });
      setCheckIns(previous => ({ ...previous, [saved.date]: saved.mood }));
      setSavedDate(saved.date);
    } catch {
      setSaveError(true);
    } finally {
      setSaving(false);
    }
  }

  const firstDay = new Date(month + '-01T12:00:00');
  const year = firstDay.getFullYear();
  const monthIndex = firstDay.getMonth();
  const monthLabel = firstDay.toLocaleDateString(locale(), { month: 'long', year: 'numeric' });
  const currentDateLabel = new Date(today + 'T12:00:00').toLocaleDateString(locale(), { month: 'long', day: 'numeric' });
  const firstColumn = (firstDay.getDay() + 6) % 7;
  const daysInMonth = new Date(year, monthIndex + 1, 0).getDate();
  const weekCount = Math.ceil((firstColumn + daysInMonth) / 7);
  const weekdays = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, i + 1));
  const lastMonth = Object.keys(checkIns).reduce((latest, day) => day.slice(0, 7) > latest ? day.slice(0, 7) : latest, todayMonth);

  function changeMonth(delta: number) {
    setMonth(localDate(new Date(year, monthIndex + delta, 1)).slice(0, 7));
  }

  return <section className="mood-calendar panel" aria-labelledby="mood-calendar-title">
    <h2 id="mood-calendar-title">{tr('Mood calendar')}</h2>
    <div className="daily-check-in" role="group" aria-labelledby="check-in-title">
      <h3 id="check-in-title">{tr('How are you feeling today?')}</h3>
      <p className="small muted">{currentDateLabel} · {tr('You can update your mood throughout the day.')}</p>
      <div className="mood-options">
        {moodOrder.map(value => <button type="button" key={value} className={`mood-color-${value}`}
          aria-label={tr(labels[value - 1])} title={tr(labels[value - 1])} aria-pressed={checkIns[today] === value}
          disabled={loading || loadError || saving} onClick={() => saveMood(value)}>
          <MoodFace value={value} />
        </button>)}
      </div>
      <div className="mood-feedback" role="status">
        {loading ? tr('Loading your moods…') : saving ? tr('Saving…') : savedDate === today ? tr('Your mood is saved.') : ''}
      </div>
      {loadError && <div className="error" role="alert">{tr('Could not load your moods.')}
        <button className="text-button" onClick={() => setRevision(n => n + 1)}>{tr('Try again')}</button>
      </div>}
      {saveError && <p className="error" role="alert">{tr('Could not save your mood. Select it again to retry.')}</p>}
    </div>

    <div className="calendar-toolbar">
      <button type="button" className="icon-button" aria-label={tr('Previous month')} onClick={() => changeMonth(-1)}><ChevronLeft size={18} /></button>
      <span className="calendar-month" aria-live="polite">{monthLabel}</span>
      <button type="button" className="icon-button" aria-label={tr('Next month')} disabled={month >= lastMonth} onClick={() => changeMonth(1)}><ChevronRight size={18} /></button>
    </div>
    <table className="calendar-days">
      <caption className="sr-only">{monthLabel}</caption>
      <thead><tr>{weekdays.map(day => <th key={day.getDay()} scope="col" aria-label={day.toLocaleDateString(locale(), { weekday: 'long' })}>
        {day.toLocaleDateString(locale(), { weekday: 'short' })}
      </th>)}</tr></thead>
      <tbody>{Array.from({ length: weekCount }, (_, week) => <tr key={week}>
        {weekdays.map((_, column) => {
          const day = week * 7 + column - firstColumn + 1;
          if (day < 1 || day > daysInMonth) return <td key={column} />;
          const date = `${month}-${String(day).padStart(2, '0')}`;
          const mood = checkIns[date];
          const label = mood ? tr(labels[mood - 1]) : undefined;
          return <td key={column}><time dateTime={date} aria-current={date === today ? 'date' : undefined}
            className={mood ? `calendar-day has-mood mood-color-${mood}` : 'calendar-day'} title={label}>
            {day}{label && <span className="sr-only"> · {label}</span>}
          </time></td>;
        })}
      </tr>)}</tbody>
    </table>
    {month !== todayMonth && <button className="text-button calendar-today" onClick={() => setMonth(todayMonth)}>{tr('Back to this month')}</button>}
    <ul className="mood-legend" aria-label={tr('Mood colors')}>
      {moodOrder.map(value => <li key={value} className={`mood-color-${value}`}>
        <span className="mood-swatch" aria-hidden="true" /><span aria-hidden="true">–</span>
        <span>{tr(labels[value - 1])}</span><MoodFace value={value} />
      </li>)}
    </ul>
  </section>;
}
