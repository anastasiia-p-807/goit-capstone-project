import { t as tr, useLocale, locale } from './interfaceLanguage';
import { useEffect, useState } from 'react';
import { ArrowUpRight, BookOpen, Bookmark, Check, X } from 'lucide-react';

type Material = {
  unit_id: string; title: string; book_title: string; authors: string[];
  language: string; url: string | null; access_type: string; chapter_number: string;
  summary: string; reading_goal: string; reason: string; estimated_minutes: number | null;
  difficulty: string | null; standalone: boolean | null; prerequisite_unit_ids: string[];
  review_status: string; state: string | null;
};
type Collection = {
  items: Material[]; status: string; preview: boolean;
  basis: { entry_id: string; entry_date: string; title: string } | null;
  topics: { marker_id: string; name_uk: string }[];
};
type Section = 'recommended' | 'saved' | 'read';
const nice = (value: string) => tr(value.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase()));
const dateLabel = (value: string) => new Date(value + 'T12:00:00').toLocaleDateString(locale(), { year: 'numeric', month: 'short', day: 'numeric' });
const notices: Record<string, string> = {
  no_entries: 'Your first entry can be a starting point. You can also choose a reading topic yourself.',
  choose_topic: 'There is no clear reading direction from this entry. You can choose a topic yourself.',
  empty: 'No suitable material is available for this selection yet. Your saved reading stays in its own tab.',
  catalog_unavailable: 'Reading suggestions are temporarily unavailable. Your journal is still saved.',
};

async function readingApi<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch('/api/reading' + path, { ...options, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-Still-Client': 'web' } });
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event('session-expired'));
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : tr("Could not update your reading. Please try again."));
  }
  return response.json();
}

function ReadingCard({ item, busy, onAction }: { item: Material; busy: boolean;
  onAction: (item: Material, state: string, reason?: string) => void }) {
  const [expanded, setExpanded] = useState(false);
  const [feedback, setFeedback] = useState(false);
  const [reason, setReason] = useState('');
  const external = item.url && /^https?:\/\//i.test(item.url) ? item.url : null;
  return <article className="reading-card">
    <div className="resource-top"><BookOpen size={22} /><span>{tr("Chapter ")}{item.chapter_number} · {item.language === 'en' ? tr("English") : item.language === 'uk' ? tr('Ukrainian') : item.language}</span></div>
    {item.review_status === 'draft' && <p className="reading-preview-label">{tr("Editorial review pending")}</p>}
    <h3>{item.title}</h3><p className="reading-book">{item.book_title}</p><p className="author">{item.authors.join(', ')}</p>
    <p className="reason">{item.reason}</p>
    <button className="text-button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{expanded ? tr("Hide details") : tr("View material")}</button>
    {expanded && <div className="reading-detail">
      <p>{item.summary}</p><p>{item.reading_goal}</p>
      <p className="small muted">{item.estimated_minutes ? `${tr('About')} ${item.estimated_minutes} ${tr('minutes')} · ` : ''}{nice(item.access_type)} · {tr('Find chapter')} {item.chapter_number} {tr('in the linked source. Full text is not hosted here.')}</p>
      {item.standalone === false && <p className="small muted">{tr("Earlier chapters may be needed before this material.")}</p>}
      {external ? <a className="text-button" href={external} target="_blank" rel="noopener noreferrer">{tr("Where to read ")}<ArrowUpRight size={16} /><span className="sr-only">{tr(" (opens in a new tab)")}</span></a> : <p className="small muted">{tr("Look for this book in your library.")}</p>}
    </div>}
    <div className="reading-actions">
      {item.state !== 'saved' && <button className="secondary" disabled={busy} onClick={() => onAction(item, 'saved')}><Bookmark size={15} />{item.state === 'read' ? tr("Move to saved") : tr("Save for later")}</button>}
      {item.state !== 'read' && <button className="secondary" disabled={busy} onClick={() => onAction(item, 'read')}><Check size={15} />{tr("Mark as read")}</button>}
      {item.state && <button className="text-button" disabled={busy} onClick={() => onAction(item, 'none')}>{tr("Remove from list")}</button>}
      {!item.state && <button className="text-button" aria-expanded={feedback} disabled={busy} onClick={() => setFeedback(!feedback)}><X size={15} />{tr("Not for me")}</button>}
    </div>
    {feedback && <form className="reading-feedback" onSubmit={event => { event.preventDefault(); onAction(item, 'dismissed', reason || undefined); }}>
      <label>{tr("Reason (optional)")}<select value={reason} onChange={e => setReason(e.target.value)}>
        <option value="">{tr("Prefer not to say")}</option><option value="not_my_topic">{tr("Not my topic")}</option><option value="too_difficult">{tr("Too difficult")}</option><option value="already_read">{tr("Already read")}</option><option value="other">{tr("Other")}</option>
      </select></label><button className="secondary" disabled={busy}>{tr("Hide suggestion")}</button>
      <button type="button" className="text-button" disabled={busy} onClick={() => setFeedback(false)}>{tr("Cancel")}</button>
    </form>}
  </article>;
}

export function ReadingPanel({ compact = false, entryId, onBrowse, onLoadSettled }: {
  compact?: boolean; entryId?: string; onBrowse?: () => void; onLoadSettled?: () => void;
}) {
  const { reading_language } = useLocale();
  const [section, setSection] = useState<Section>('recommended');
  const [topic, setTopic] = useState('');
  const [preview, setPreview] = useState(false);
  const [data, setData] = useState<Collection | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    const query = new URLSearchParams({ section });
    if (section === 'recommended') {
      if (preview) { query.set('preview', 'true'); query.set('topic', topic || 'anxiety'); }
      else { if (entryId) query.set('entry_id', entryId); if (topic) query.set('topic', topic); }
    }
    readingApi<Collection>('?' + query, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setData(result);
    }).catch(e => { if (!controller.signal.aborted) { setError(e.message); setData(null); } })
      .finally(() => {
        if (controller.signal.aborted) return;
        setLoading(false);
        onLoadSettled?.();
      });
    return () => controller.abort();
  }, [entryId, section, topic, preview, revision, reading_language, onLoadSettled]);

  async function act(item: Material, state: string, reason?: string) {
    setBusy(true); setError(''); setMessage('');
    try {
      await readingApi('/' + encodeURIComponent(item.unit_id) + '/state', { method: 'PUT',
        body: JSON.stringify({ state, reason }) });
      setMessage(state === 'saved' ? "Saved for later." : state === 'read' ? "Added to your reading history." : state === 'dismissed' ? "Suggestion hidden. This does not change your journal analysis." : "Removed from your list.");
      if (compact) {
        setData(current => {
          if (!current) return current;
          const items = current.items.filter(card => card.unit_id !== item.unit_id);
          return { ...current, items, status: items.length ? current.status : 'finished' };
        });
      } else {
        setRevision(n => n + 1);
      }
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const showingPreview = section === 'recommended' && preview;
  const finished = compact && data?.status === 'finished';
  return <section className={compact ? 'reading-panel reading-inline' : 'reading-panel'} aria-label={tr("Reading suggestions")}>
    {compact ? !finished && <div className="section-title"><BookOpen size={19} /><h3>{tr("Something you might find helpful")}</h3></div>
      : <><div className="reading-heading"><h2>{tr("Reading suggestions")}</h2><p className="muted">{tr("A chapter to explore now, or something to keep for later.")}</p></div>
        <div className="filter-row" aria-label={tr("Reading lists")}>{(['recommended', 'saved', 'read'] as Section[]).map(value => <button key={value} disabled={busy} aria-pressed={section === value} className={section === value ? 'active' : ''} onClick={() => { setSection(value); setMessage(''); }}>{value === 'recommended' ? tr("Picked for you") : value === 'saved' ? tr("Saved") : tr("Read")}</button>)}</div>
        {section === 'recommended' && <div className="reading-controls">
          <label>{tr("Choose a reading topic")}<select disabled={busy} value={topic} onChange={e => { setTopic(e.target.value); setMessage(''); }}>
            <option value="">{showingPreview ? tr("Anxiety (preview example)") : entryId ? tr("Use this entry") : tr("Use my latest entry")}</option>
            {data?.topics.map(t => <option key={t.marker_id} value={t.marker_id}>{locale() === 'uk' ? t.name_uk : nice(t.marker_id)}</option>)}
          </select></label>
          <label className="reading-preview-toggle"><input type="checkbox" checked={preview} disabled={busy} onChange={e => { setPreview(e.target.checked); setMessage(''); }} />{tr("Preview draft catalogue")}</label>
        </div>}
      </>}
    {!finished && <p className="small muted">{tr('Reading language')}: {tr(reading_language === 'uk' ? 'Ukrainian' : 'English')}</p>}
    {showingPreview && <p className="demo-banner">{tr("Catalogue preview using a selected topic, not your journal. Chapter matches are provisional and have not passed content review.")}</p>}
    {message && <p className="success" role="status">{tr(message)}</p>}
    {error && <div className="error" role="alert">{tr(error)}{(!compact || !data) && <button className="text-button" onClick={() => setRevision(n => n + 1)}>{tr("Try again")}</button>}</div>}
    {loading ? <p className="muted" role="status">{tr("Finding something to read…")}</p> : data && !finished && <>
      {data.basis && <p className="small muted">{tr("Based on your entry from ")}{dateLabel(data.basis.entry_date)}: {data.basis.title}</p>}
      {data.status === 'support' ? <div className="reading-support" role="status"><h3>{tr("You do not have to face this alone.")}</h3><p>{tr("If this reflects how you feel now, consider reaching out to someone you trust or a mental health professional. If you may act on thoughts of harming yourself or are in immediate danger, contact local emergency services now.")}</p><p>{tr("Reading suggestions are paused for this entry.")}</p></div>
        : data.items.length ? <div className="reading-grid">{data.items.map(item => <ReadingCard key={item.unit_id} item={item} busy={busy || loading} onAction={act} />)}</div>
        : <p className="reading-empty">{section === 'saved' ? tr("Save a material to find it here later.") : section === 'read' ? tr("Materials you mark as read will appear here.") : showingPreview ? tr("No preview materials match this topic, or they are already in your lists.") : tr(notices[data.status] || notices.empty)}</p>}
    </>}
    {compact && onBrowse && <button className="text-button" onClick={onBrowse}>{tr("Go to For you ")}<ArrowUpRight size={16} /></button>}
  </section>;
}
