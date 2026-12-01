import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Check, ChevronDown, LogOut, X } from 'lucide-react';
import { api } from './api';
import { setLocale, t, type Preferences } from './interfaceLanguage';

type Props = {
  username: string;
  consent: boolean | null;
  settingsAvailable: boolean;
  languageBusy: boolean;
  loggingOut: boolean;
  onLogout: () => void;
  children: ReactNode;
};

export function AccountMenu({ username, consent, settingsAvailable, languageBusy, loggingOut, onLogout, children }: Props) {
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const status = consent === null ? 'No choice recorded' : consent ? 'Permission granted' : 'Permission declined';
  const unanswered = settingsAvailable && consent === null;

  useEffect(() => {
    if (!open) return;
    function dismiss(event: PointerEvent | FocusEvent) {
      if (!dialog.current?.open && !root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
    };
  }, [open]);

  async function saveConsent(allowed: boolean) {
    setSaving(true);
    setError('');
    try {
      const prefs = await api<Preferences>('/preferences', {
        method: 'PUT', body: JSON.stringify({ training_consent: allowed }),
      });
      setLocale(prefs);
      dialog.current?.close();
    } catch {
      setError('Could not save your choice. Please try again.');
    } finally {
      setSaving(false);
    }
  }

  return <div className="account-menu" ref={root} onKeyDown={event => {
    if (event.key === 'Escape' && open && !dialog.current?.open) {
      setOpen(false);
      trigger.current?.focus();
    }
  }}>
    <button className="account-trigger" type="button" ref={trigger} aria-expanded={open}
      aria-controls="account-settings" onClick={() => setOpen(!open)}>
      <span className="username">{username}</span>
      {unanswered && <><span className="consent-dot" /><span className="sr-only">{t('Training permission unanswered')}</span></>}
      <ChevronDown size={15} aria-hidden="true" />
    </button>
    <div id="account-settings" className="account-dropdown" hidden={!open}>
      {children}
      <button type="button" className="account-action" aria-haspopup="dialog" disabled={!settingsAvailable || languageBusy}
        onClick={() => { setError(''); dialog.current?.showModal(); }}>
        {t('Permission to use entries')}
        {settingsAvailable && <span className="consent-mark" title={t(status)}>
          {unanswered ? <span className="consent-dot" /> : <Check size={16} className={consent ? 'granted' : 'declined'} aria-hidden="true" />}
          <span className="sr-only">{t(status)}</span>
        </span>}
      </button>
      <button type="button" className="account-action sign-out" disabled={loggingOut} onClick={onLogout}>
        <LogOut size={18} aria-hidden="true" />{t('Sign out')}
      </button>
    </div>
    <dialog className="consent-dialog" ref={dialog} aria-labelledby="consent-question" aria-describedby="consent-hint"
      onCancel={event => { if (saving) event.preventDefault(); }}>
      <button type="button" className="icon-button dialog-close" aria-label={t('Close')} disabled={saving}
        onClick={() => dialog.current?.close()}><X size={18} /></button>
      <h2 id="consent-question">{t('May we use your past and future journal entries to train the model?')}</h2>
      <p id="consent-hint">{t('You can change your choice at any time.')}</p>
      {error && <p className="error" role="alert">{t(error)}</p>}
      <div className="consent-actions">
        <button type="button" className="secondary" disabled={saving} aria-pressed={consent === false}
          onClick={() => saveConsent(false)}>{consent === false && <Check size={16} />}{t('Do not allow')}</button>
        <button type="button" className="secondary" disabled={saving} aria-pressed={consent === true}
          onClick={() => saveConsent(true)}>{consent === true && <Check size={16} />}{t('Allow')}</button>
      </div>
    </dialog>
  </div>;
}
