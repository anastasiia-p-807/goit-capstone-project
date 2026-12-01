import { t as tr, useLocale, locale, setLocale, type Preferences } from './interfaceLanguage';
import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BookOpen, Feather, ChartNoAxesColumnIncreasing, Library, FlaskConical, Plus, Search, ArrowUpRight, Trash2, ChevronLeft, ChevronRight, Check, Leaf } from 'lucide-react';
import './style.css';
import { ReadingPanel } from './Reading';
import { AccountMenu } from './AccountMenu';
import { api } from './api';
import { localDate, MoodCalendar } from './MoodCalendar';

type User = { id: string; username: string };
type Resource = { id: string; title: string; author: string; kind: string; description: string; topics: string[]; url: string; color: string; reason?: string };
type Analysis = { status: string; markers?: { label: string; score: number }[]; emotions: { label: string; score: number }[]; model_version: string | null; truncated?: boolean; max_length?: number };
type Entry = { id: string; title: string; content: string; entry_date: string; topic: string | null; analysis: Analysis; recommendations: Resource[] };
type Draft = Pick<Entry, 'title' | 'content' | 'entry_date' | 'topic'>;
type Summary = { entries: number; writing_days: number; markers: { label: string; count: number }[]; model_versions: Record<string, number>; days: { check_ins: number }[] };
type Status = { model_ready: boolean; registration_open: boolean };
type InsightSection = 'reading' | 'archive';
const pagePaths = { journal: '/', insights: '/insights', library: '/library', demo: '/demo' } as const;
const location = window.location;
const page = (Object.keys(pagePaths) as (keyof typeof pagePaths)[])
  .find(key => pagePaths[key] === location.pathname) ?? 'journal';
const readingEntry = new URLSearchParams(location.search).get('entry') ?? undefined;
const insightTarget: InsightSection | undefined = location.hash === '#entry-archive' ? 'archive' : location.hash === '#reading' ? 'reading' : undefined;
const journalPath = (id: string) => `${pagePaths.journal}?entry=${encodeURIComponent(id)}`;
const nice = (s: string) => tr(s.replaceAll('_', ' ').replaceAll('-', ' ').replace(/^./, c => c.toUpperCase()));
const dateLabel = (s: string) => new Date(s + 'T12:00:00').toLocaleDateString(locale(), { month: 'short', day: 'numeric', year: 'numeric' });
const entryDraft = (item: Entry | null): Draft => item
  ? { title: item.title, content: item.content, entry_date: item.entry_date, topic: item.topic }
  : { title: '', content: '', entry_date: localDate(), topic: null };

function ErrorBox({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="error" role="alert">{tr(message)}{retry && <button className="text-button" onClick={retry}>{tr("Try again")}</button>}</div>;
}
function ResourceCard({ item }: { item: Resource }) {
  return <article className={'resource-card ' + item.color}>
    <div className="resource-top"><BookOpen size={25} /><span>{tr(item.kind)} · {tr("English")}</span></div>
    <h3>{item.title}</h3><p className="author">{item.author}</p><p>{tr(item.description)}</p>
    {item.reason && <p className="reason">{tr(item.reason)}</p>}
    <a href={item.url} target="_blank" rel="noopener noreferrer">{tr("Open resource ")}<ArrowUpRight size={16} /><span className="sr-only">{tr(" (opens in a new tab)")}</span></a>
  </article>;
}
function AnalysisView({ analysis, recommendations }: { analysis: Analysis; recommendations: Resource[] }) {
  const markers = analysis.markers ?? analysis.emotions;
  return <section className="reflection"><div className="section-title"><Leaf size={19} /><h3>{analysis.status === 'demo' ? tr("Example reflection") : tr("Your reflection")}</h3></div>
    {analysis.status === 'demo' && <p className="demo-note">{tr("DEMO · Handwritten labels and scores, not model predictions.")}</p>}
    {analysis.status === 'unavailable' && <p className="muted">{tr("Your words are saved. Text analysis is currently unavailable. Your mood history is saved separately.")}</p>}
    {analysis.status === 'uncertain' && <p className="muted">{tr("No text marker reached the selection threshold. Your own interpretation comes first.")}</p>}
    {markers.length > 0 && <><div className="emotion-tags">{markers.map(e => <span key={e.label}>{nice(e.label)} <b>{e.score.toFixed(2)}</b></span>)}</div><p className="small muted">{tr("Scores are model outputs from 0 to 1, not calibrated probabilities or a measure of how strongly you feel. Your mood check-in is not used in this analysis.")}</p></>}
    {analysis.truncated && <p className="muted">{tr("This is a long entry. Only its beginning was analysed; the rest is saved in your journal.")}</p>}
    {recommendations.length > 0 && <div className="recommended">{recommendations.map(r => <ResourceCard key={r.id} item={r} />)}</div>}
  </section>;
}

function Auth({ onUser, registration, onDemo }: { onUser: (u: User) => void; registration: boolean; onDemo: () => void }) {
  const [register, setRegister] = useState(false);
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try { const result = await api<{ user: User }>('/auth/' + (register ? 'register' : 'login'), { method: 'POST', body: JSON.stringify({ username, password }) }); onUser(result.user); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <div className="welcome"><section className="welcome-story"><div className="eyebrow">{tr("A LITTLE SPACE FOR YOURSELF")}</div><h1>{tr("Slow down.")}<br />{tr("Let it out.")}<br /><em>{tr("Find your still.")}</em></h1><p>{tr("A quiet place to put your day into words, notice how you feel, and find something worth reading.")}</p><div className="welcome-illustration"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><Feather size={72} strokeWidth={1} /></div><button className="text-button" onClick={onDemo}>{tr("Explore an example reflection ")}<ArrowUpRight size={17} /></button></section>
    <section className="auth-card"><span className="eyebrow">{tr("YOUR JOURNAL, YOUR PACE")}</span><h2>{register ? tr("Make a little space.") : tr("Welcome back.")}</h2><p className="muted">{register ? tr("Create an account to start your own journal.") : tr("Sign in and pick up where you left off.")}</p>
      <form onSubmit={submit}><label>{tr("Username")}<input autoComplete="username" required minLength={3} maxLength={32} pattern="[a-zA-Z0-9_-]+" value={username} onChange={e => setUsername(e.target.value)} /></label><p className="field-hint">{tr("3–32 letters, numbers, underscores or hyphens.")}</p><label>{tr("Password")}<input type="password" autoComplete={register ? 'new-password' : 'current-password'} required minLength={10} maxLength={128} value={password} onChange={e => setPassword(e.target.value)} /></label><p className="field-hint">{tr("At least 10 characters.")}</p>{error && <ErrorBox message={error} />}<button className="primary full" disabled={busy}>{busy ? tr("Please wait…") : register ? tr("Create account") : tr("Sign in")} <ArrowUpRight size={18} /></button></form>
      {registration && <p className="auth-switch">{register ? tr("Already have an account?") : tr("New to Still?")} <button className="text-button" disabled={busy} onClick={() => { setRegister(!register); setError(''); }}>{register ? tr("Sign in") : tr("Create an account")}</button></p>}
      <p className="small muted">{tr("Entries are stored on the server running this app. This prototype has no password recovery; keep your credentials somewhere safe.")}</p>
    </section></div>;
}

function EntryList({ archive = false, revision = 0, selectedId, busy, onOpen, onLoadSettled }: {
  archive?: boolean; revision?: number; selectedId?: string; busy?: boolean; onOpen: (item: Entry) => void;
  onLoadSettled?: () => void;
}) {
  const limit = archive ? 8 : 3;
  const [entries, setEntries] = useState<Entry[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!archive) return;
    const timer = window.setTimeout(() => {
      const next = query.trim();
      if (next !== search) { setSearch(next); setOffset(0); }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [archive, query, search]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    const params = new URLSearchParams({ q: search, limit: String(limit), offset: String(offset) });
    api<{ items: Entry[]; total: number }>('/entries?' + params, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        setEntries(data.items);
        setTotal(data.total);
        if (offset > 0 && data.items.length === 0) setOffset(Math.max(0, offset - limit));
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => {
        if (controller.signal.aborted) return;
        setLoading(false);
        onLoadSettled?.();
      });
    return () => controller.abort();
  }, [search, offset, limit, revision, retry, onLoadSettled]);

  return <div className="entry-list">
    {archive && <>
      <label className="search archive-search"><Search size={18} />
        <input aria-label={tr("Search entries")} placeholder={tr("Find in your entries…")} maxLength={200}
          value={query} onChange={e => setQuery(e.target.value)} />
      </label>
      <div className="list-heading"><span>{tr("Entries found")} · {total.toLocaleString(locale())}</span><span>{tr("NEWEST FIRST")}</span></div>
    </>}
    {loading ? <p className="list-message" role="status">{tr("Loading your journal…")}</p>
      : error ? <ErrorBox message={error} retry={() => setRetry(n => n + 1)} />
      : entries.length === 0 ? <div className="empty-list"><Feather size={28} />
        <h3>{search ? tr("No matching entries") : tr("Your story starts here")}</h3>
        <p>{search ? tr("Try a different word or clear your search.") : tr("Write your first entry. There is no perfect way to begin.")}</p>
      </div> : <div className="entry-cards">{entries.map(item => <button type="button" disabled={busy}
        className={'entry-item ' + (selectedId === item.id ? 'selected' : '')} key={item.id} onClick={() => onOpen(item)}>
        <time className="entry-date" dateTime={item.entry_date}>{dateLabel(item.entry_date)}</time>
        <strong>{item.title}</strong><span className="excerpt">{item.content}</span>
        {item.topic && <span className="topic-pill">{nice(item.topic)}</span>}
      </button>)}</div>}
    {archive && total > limit && <div className="pagination">
      <button aria-label={tr("Previous page")} disabled={offset === 0 || loading} onClick={() => setOffset(n => n - limit)}><ChevronLeft size={18} /></button>
      <span>{Math.floor(offset / limit) + 1} / {Math.ceil(total / limit)}</span>
      <button aria-label={tr("Next page")} disabled={offset + limit >= total || loading} onClick={() => setOffset(n => n + limit)}><ChevronRight size={18} /></button>
    </div>}
  </div>;
}

function Journal({ onDirty }: { onDirty: (dirty: boolean) => void }) {
  const [entryId] = useState(() => new URLSearchParams(window.location.search).get('entry'));
  const editorRef = useRef<HTMLElement>(null);
  const [selected, setSelected] = useState<Entry | null>(null);
  const [draft, setDraft] = useState(() => entryDraft(null));
  const [baseline, setBaseline] = useState(() => JSON.stringify(draft));
  const [openingEntry, setOpeningEntry] = useState(!!entryId);
  const dirty = JSON.stringify(draft) !== baseline;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [revision, setRevision] = useState(0);

  useEffect(() => { onDirty(dirty); return () => onDirty(false); }, [dirty, onDirty]);
  useEffect(() => {
    if (!entryId) return;
    const controller = new AbortController();
    api<Entry>(`/entries/${encodeURIComponent(entryId)}`, { signal: controller.signal })
      .then(item => { if (!controller.signal.aborted) loadEntry(item); })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setOpeningEntry(false); });
    return () => controller.abort();
  }, [entryId]);
  useEffect(() => { if (entryId && !openingEntry) editorRef.current?.focus(); }, [entryId, openingEntry]);

  function loadEntry(item: Entry | null) {
    const next = entryDraft(item);
    setSelected(item);
    setDraft(next);
    setBaseline(JSON.stringify(next));
  }
  function open(item: Entry | null) {
    if (busy || (dirty && !window.confirm(tr("Discard your unsaved changes?")))) return;
    loadEntry(item);
    window.history.replaceState(null, '', item ? journalPath(item.id) : pagePaths.journal);
    setError('');
    setMessage('');
    editorRef.current?.focus();
  }
  async function save(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError(''); setMessage('');
    try {
      const item = await api<Entry>(selected ? `/entries/${selected.id}` : '/entries', {
        method: selected ? 'PUT' : 'POST', body: JSON.stringify(draft),
      });
      loadEntry(item);
      window.history.replaceState(null, '', journalPath(item.id));
      setRevision(n => n + 1);
      setMessage("Your entry is saved.");
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function remove() {
    if (!selected || !window.confirm(tr("Permanently delete this entry? This cannot be undone."))) return;
    setBusy(true); setError(''); setMessage('');
    try {
      await api(`/entries/${selected.id}`, { method: 'DELETE' });
      loadEntry(null);
      window.history.replaceState(null, '', pagePaths.journal);
      setRevision(n => n + 1);
      setMessage("Entry deleted.");
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  if (openingEntry) return <p role="status">{tr("Loading your journal…")}</p>;
  return <>
    <div className="page-heading"><div><div className="eyebrow">{tr("ONE DAY AT A TIME")}</div><h1>{tr("Your journal")}</h1><p>{tr("A few words can make a little room.")}</p></div>
      {selected && <button className="primary" onClick={() => open(null)} disabled={busy}><Plus size={18} />{tr(" New entry")}</button>}
    </div>
    <div className="journal-grid">
      <MoodCalendar />
      <section className="editor-card" ref={editorRef} tabIndex={-1} aria-labelledby="editor-title">
        <form onSubmit={save}><fieldset disabled={busy}>
          <div className="editor-toolbar"><span id="editor-title" className="eyebrow">{selected ? tr("YOUR ENTRY") : tr("A FRESH PAGE")}</span>
            <label className="date-input"><span className="sr-only">{tr("Entry date")}</span><input type="date" required value={draft.entry_date} onChange={e => setDraft({ ...draft, entry_date: e.target.value })} /></label>
          </div>
          <label><span className="sr-only">{tr("Entry title")}</span><input className="title-input" placeholder={tr("Give today a title…")} maxLength={120} value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })} /></label>
          <label><span className="sr-only">{tr("Journal entry")}</span><textarea className="writing-area" required placeholder={tr("What's taking up space in your mind? Start wherever you are.")} value={draft.content} onChange={e => setDraft({ ...draft, content: e.target.value })} /></label>
          <div className="writing-footer"><span>{draft.content.length.toLocaleString(locale())} {tr("characters")}</span></div>
          <div className="save-row"><span className="small muted">{dirty ? tr("Unsaved changes") : selected ? tr("Saved to your journal") : tr("A little honesty is enough.")}</span>
            <div>{selected && <button className="icon-button danger" type="button" aria-label={tr("Delete entry")} onClick={remove}><Trash2 size={18} /></button>}
              <button className="primary" disabled={!draft.content.trim()}>{busy ? tr("Saving…") : <><Check size={17} />{tr(" Save entry")}</>}</button>
            </div>
          </div>
        </fieldset></form>
        {error && <ErrorBox message={error} />}
        {message && <p className="success" role="status">{tr(message)}</p>}
        {selected && !dirty && <ReadingPanel key={`${selected.id}:${revision}`} compact entryId={selected.id}
          onBrowse={() => window.location.assign(`${pagePaths.insights}?entry=${encodeURIComponent(selected.id)}#reading`)} />}
      </section>
    </div>
    <section className="recent-entries" aria-labelledby="recent-entries-title">
      <h2 id="recent-entries-title">{tr("Recent entries")}</h2>
      <EntryList revision={revision} selectedId={selected?.id} busy={busy} onOpen={open} />
      <button type="button" className="secondary" disabled={busy} onClick={() => window.location.assign(`${pagePaths.insights}#entry-archive`)}>{tr("View all entries")}<ArrowUpRight size={17} /></button>
    </section>
  </>;
}

function Insights({ readingEntry, target, onOpenEntry }: {
  readingEntry?: string; target?: InsightSection; onOpenEntry: (item: Entry) => void;
}) {
  const [data, setData] = useState<Summary | null>(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const readingRef = useRef<HTMLDivElement>(null);
  const archiveRef = useRef<HTMLElement>(null);
  const archiveScrolled = useRef(false);
  const [readingReady, setReadingReady] = useState(false);
  const [entriesReady, setEntriesReady] = useState(false);
  const markReadingReady = useCallback(() => setReadingReady(true), []);
  const markEntriesReady = useCallback(() => setEntriesReady(true), []);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    api<Summary>('/summary', { signal: controller.signal }).then(setData)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [revision]);
  useEffect(() => {
    if (target === 'reading') readingRef.current?.focus();
  }, [target]);
  useLayoutEffect(() => {
    if (target !== 'archive' || archiveScrolled.current || (!data && !error) || !readingReady || !entriesReady) return;
    const archive = archiveRef.current;
    if (!archive) return;
    archive.focus({ preventScroll: true });
    archive.scrollIntoView({ block: 'start' });
    archiveScrolled.current = true;
  }, [target, data, error, readingReady, entriesReady]);

  return <>
    <div className="page-heading"><h1>{tr("Insights for You")}</h1></div>
    {error ? <ErrorBox message={error} retry={() => setRevision(n => n + 1)} /> : !data ? <p role="status">{tr("Loading your insights…")}</p>
      : <div className="stat-grid">
        <div><span>{tr("Words into moments")}</span><strong>{data.entries}</strong><p>{tr("journal entries")}</p></div>
        <div><span>{tr("Showing up for yourself")}</span><strong>{data.writing_days}</strong><p>{tr("days with an entry")}</p></div>
        <div><span>{tr("Checking in")}</span><strong>{data.days.reduce((n, d) => n + d.check_ins, 0)}</strong><p>{tr("self-reported mood check-ins")}</p></div>
        <section className="panel marker-panel">
          <h2>{tr("Markers in your words")}</h2>
          <p className="muted small">{tr("Number of saved entries with each text marker. Your mood ratings and demo examples are excluded.")}</p>
          {Object.keys(data.model_versions).length > 1 && <p className="muted small">{tr("These results include different model versions. Older entries keep their original analysis.")}</p>}
          {data.markers.length === 0 ? <p className="muted small">{tr("No text markers yet. Your journal and mood tracking work without a connected model.")}</p>
            : <ul className="marker-counts">{data.markers.map(e => <li key={e.label}><span>{nice(e.label)}</span><b>{e.count}</b></li>)}</ul>}
        </section>
      </div>}
    <div id="reading" className="insights-reading" ref={readingRef} tabIndex={-1} aria-label={tr("Reading suggestions")}>
      <ReadingPanel entryId={readingEntry} onLoadSettled={target === 'archive' ? markReadingReady : undefined} />
    </div>
    <section id="entry-archive" className="entry-archive" ref={archiveRef} tabIndex={-1} aria-labelledby="entry-archive-title">
      <h2 id="entry-archive-title">{tr("All entries")}</h2>
      <EntryList archive onOpen={onOpenEntry} onLoadSettled={target === 'archive' ? markEntriesReady : undefined} />
    </section>
  </>;
}

type LibraryBook = { source_id: string; title: string; authors: string[]; language: string; url: string | null;
  units: { unit_id: string; title: string; chapter_number: string; summary: string; reading_goal: string; locator: string; topics: string[] }[] };
function LibraryPage() {
  const { reading_language } = useLocale();
  const [items, setItems] = useState<LibraryBook[] | null>(null);
  const [query, setQuery] = useState(''); const [error, setError] = useState(''); const [revision, setRevision] = useState(0);
  useEffect(() => { const c = new AbortController(); setError(''); setItems(null);
    api<{ items: LibraryBook[] }>('/reading/catalog', { signal: c.signal }).then(d => setItems(d.items))
      .catch(e => { if (!c.signal.aborted) setError(e.message); }); return () => c.abort();
  }, [reading_language, revision]);
  const search = query.trim().toLocaleLowerCase();
  const visible = items?.filter(book => [book.title, ...book.authors, ...book.units.map(unit => unit.title)].join(' ').toLocaleLowerCase().includes(search));
  return <><div className="page-heading"><div><div className="eyebrow">{tr('SOMETHING TO TAKE WITH YOU')}</div><h1>{tr('Reading room')}</h1><p>{tr('Books and chapters in your reading language.')}</p></div></div>
    <label className="search library-search"><Search size={18} /><input aria-label={tr('Search books and chapters')} placeholder={tr('Search books and chapters')} value={query} onChange={e => setQuery(e.target.value)} maxLength={200} /></label>
    {error ? <ErrorBox message={error} retry={() => setRevision(n => n + 1)} /> : !items ? <p role="status">{tr('Loading resources…')}</p> : <>
      <p className="small muted">{tr('Books')}: {items.length} · {tr('Chapters')}: {items.reduce((sum, book) => sum + book.units.length, 0)} · {tr('Ukrainian')}</p>
      {!visible?.length ? <p className="reading-empty">{tr('No books match your search.')}</p> : <div className="resource-grid">{visible.map(book => <article className="resource-card library-book" key={book.source_id}>
        <div className="resource-top"><BookOpen size={25} /><span>{tr('Ukrainian')}</span></div><h2>{book.title}</h2><p className="author">{book.authors.join(', ')}</p>
        <details className="library-chapters"><summary>{tr('View chapters')} ({book.units.length})</summary><ol>{book.units.map(unit => <li key={unit.unit_id} value={Number(unit.chapter_number)}><h3>{unit.title}</h3><p>{unit.summary}</p><p className="small">{unit.reading_goal}</p></li>)}</ol></details>
        {book.url && /^https?:\/\//i.test(book.url) && <a href={book.url} target="_blank" rel="noopener noreferrer">{tr('Where to read')}<ArrowUpRight size={16} /><span className="sr-only">{tr('(opens in a new tab)')}</span></a>}
      </article>)}</div>}</>}
  </>;
}

function DemoPage() {
  const [data, setData] = useState<{ items: Pick<Entry, 'id' | 'title' | 'content' | 'analysis' | 'recommendations'>[]; notice: string } | null>(null);
  const [selected, setSelected] = useState(0); const [error, setError] = useState(''); const [revision, setRevision] = useState(0);
  useEffect(() => { const c = new AbortController(); setError(''); api<NonNullable<typeof data>>('/demo', { signal: c.signal }).then(setData).catch(e => { if (!c.signal.aborted) setError(e.message); }); return () => c.abort(); }, [revision]);
  const item = data?.items[selected];
  return <><div className="page-heading"><div><div className="eyebrow">{tr("A PREVIEW OF EMOTION ANALYSIS")}</div><h1>{tr("See a reflection.")}</h1><p>{tr("Explore what an analysis could look like.")}</p></div><span className="demo-badge">{tr("DEMO EXAMPLES")}</span></div>{error ? <ErrorBox message={error} retry={() => setRevision(n => n + 1)} /> : !data ? <p role="status">{tr("Loading examples…")}</p> : <><div className="demo-banner"><FlaskConical size={22} /><p>{tr(data.notice)}</p></div><div className="filter-row">{data.items.map((e, i) => <button key={e.id} className={selected === i ? 'active' : ''} aria-pressed={selected === i} onClick={() => setSelected(i)}>{tr(e.title)}</button>)}</div>{item && <article className="demo-entry panel"><span className="eyebrow">{tr("FICTIONAL JOURNAL ENTRY")}</span><h2>{tr(item.title)}</h2><p className="demo-content">{tr(item.content)}</p><AnalysisView analysis={item.analysis} recommendations={item.recommendations} /></article>}</>}</>;
}

function App() {
  const preferences = useLocale();
  const [menuOpen, setMenuOpen] = useState(false);
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [preferencesBusy, setPreferencesBusy] = useState(false);
  const [user, setUser] = useState<User | null>(null); const [status, setStatus] = useState<Status | null>(null); const [ready, setReady] = useState(false);
  const [error, setError] = useState(''); const [dirty, setDirty] = useState(false);
  const [revision, setRevision] = useState(0); const [loggingOut, setLoggingOut] = useState(false);
  const signedOut = useRef(false);
  useEffect(() => { const c = new AbortController(); setError(''); setReady(false);
    Promise.all([api<Status>('/status', { signal: c.signal }), fetch('/api/auth/me', { signal: c.signal, credentials: 'same-origin' }).then(async r => { if (r.status === 401) return null; if (!r.ok) throw new Error(tr("Could not check your session.")); return (await r.json()).user as User; })]).then(([s, u]) => { setStatus(s); setUser(u); setReady(true); }).catch(e => { if (!c.signal.aborted) setError(e.message); }); return () => c.abort();
  }, [revision]);
  useEffect(() => { const expire = () => { setError(tr("Your session expired. Copy any unsaved text before signing out and back in. Your draft remains on this page.")); }; window.addEventListener('session-expired', expire); return () => window.removeEventListener('session-expired', expire); }, []);
  useEffect(() => {
    const restore = (e: PageTransitionEvent) => { if (e.persisted) setRevision(n => n + 1); };
    window.addEventListener('pageshow', restore);
    return () => window.removeEventListener('pageshow', restore);
  }, []);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      if (!signedOut.current) { e.preventDefault(); e.returnValue = ''; }
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  async function logout() {
    if (dirty && !window.confirm(tr("Discard unsaved changes and sign out?"))) return;
    setLoggingOut(true);
    try {
      await api('/auth/logout', { method: 'POST' });
      signedOut.current = true;
      window.location.replace(pagePaths.journal);
    } catch (e) { setError((e as Error).message); } finally { setLoggingOut(false); }
  }
  useEffect(() => {
    const controller = new AbortController();
    setPreferencesReady(false);
    if (!user) { setLocale({ reading_language: 'uk', training_consent: null }); return; }
    api<Preferences>('/preferences', { signal: controller.signal }).then(prefs => {
      if (!controller.signal.aborted) { setLocale(prefs); setPreferencesReady(true); }
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [user?.id, revision]);
  async function changeInterfaceLanguage() {
    const value = preferences.ui_language === 'uk' ? 'en' : 'uk';
    if (!user) { setLocale({ ui_language: value }); return; }
    setPreferencesBusy(true);
    try { const prefs = await api<Preferences>('/preferences', { method: 'PUT', body: JSON.stringify({ ui_language: value }) }); setLocale(prefs); }
    catch { setError(tr('Language settings could not be saved.')); }
    finally { setPreferencesBusy(false); }
  }
  const languageControls = <div className="language-controls">
        <div className="language-setting"><span id="interface-language-label">{tr('Interface language')}</span>
          <div className="language-switch-row"><span lang="en">EN</span><button type="button" className="language-switch" role="switch" aria-labelledby="interface-language-label" aria-checked={preferences.ui_language === 'uk'} disabled={preferencesBusy || (!!user && !preferencesReady)} onClick={changeInterfaceLanguage}><span className="language-switch-thumb" /></button><span lang="uk">UK</span></div>
        </div>
        <div className="language-setting"><span>{tr('User language')}</span><span className="fixed-language" lang="uk">Українська</span></div>
      </div>;
  const nav = [{ id: 'journal', label: tr("Journal"), icon: Feather }, { id: 'insights', label: tr("Insights for You"), icon: ChartNoAxesColumnIncreasing }, { id: 'library', label: tr("Reading room"), icon: Library }, { id: 'demo', label: tr("ML examples"), icon: FlaskConical }] as const;
  return <div className="app"><header className="app-header"><a className="brand" href={pagePaths.journal}><span className="brand-mark"><Feather size={25} strokeWidth={1.5} /></span>still<span className="brand-dot">.</span></a><button className="menu-toggle secondary" aria-label={tr('Menu')} aria-expanded={menuOpen} aria-controls="main-menu" onClick={() => setMenuOpen(!menuOpen)}>☰ {tr('Menu')}</button><div id="main-menu" className={'main-menu ' + (menuOpen ? 'is-open' : '')} onKeyDown={e => { if (e.key === 'Escape') { setMenuOpen(false); document.querySelector<HTMLButtonElement>('.menu-toggle')?.focus(); } }}>
      {user ? <nav aria-label={tr('Main navigation')}>{nav.map(n => <a key={n.id} href={pagePaths[n.id]} aria-current={page === n.id ? 'page' : undefined}><n.icon size={17} />{n.label}</a>)}</nav> : languageControls}
    </div><div className="account">{user ? <AccountMenu key={user.id} username={user.username} consent={preferences.training_consent}
      settingsAvailable={preferencesReady} languageBusy={preferencesBusy} loggingOut={loggingOut} onLogout={logout}>{languageControls}</AccountMenu>
      : page === 'demo' && <button className="secondary" onClick={() => window.location.assign(pagePaths.journal)}>{tr("Back to sign in")}</button>}</div></header>
    <main className={'main ' + (!user && page !== 'demo' ? 'auth-main' : '')}>
      {error && <ErrorBox message={error} retry={!ready ? () => setRevision(n => n + 1) : undefined} />}
      {!ready ? !error && <p role="status">{tr("Opening your space…")}</p>
        : !user && page !== 'demo' ? <Auth registration={status?.registration_open ?? true} onUser={u => { setUser(u); setError(''); }} onDemo={() => window.location.assign(pagePaths.demo)} />
        : <>
          {user && <div className="workspace-note"><span className="status-dot" />{status?.model_ready ? tr("Text model connected") : tr("Journal ready · Text analysis unavailable")}<span>{tr("YOUR OWN PACE, ALWAYS")}</span></div>}
          {user && !preferencesReady ? <p role="status">{tr('Loading language settings…')}<button className="text-button" onClick={() => setRevision(n => n + 1)}>{tr('Try again')}</button></p>
            : page === 'journal' && user ? <Journal onDirty={setDirty} />
            : page === 'insights' && user ? <Insights readingEntry={readingEntry} target={insightTarget} onOpenEntry={entry => window.location.assign(journalPath(entry.id))} />
            : page === 'library' && user ? <LibraryPage /> : <DemoPage />}
        </>}
    </main><footer className="app-footer"><span>{tr("Still Journal")}</span><span>{tr("A space for reflection. Not a clinical assessment.")}</span><span>{tr("Take your time.")}</span></footer></div>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);
