import { useSyncExternalStore } from 'react';
import uk from './ukrainianTranslations.json';
export type Language = 'en' | 'uk';
export type Preferences = { ui_language: Language; reading_language: Language; training_consent: boolean | null };
let state: Preferences = { ui_language: 'en', reading_language: 'uk', training_consent: null };
try { state.ui_language = localStorage.getItem('still-ui-language') === 'uk' ? 'uk' : 'en'; } catch { /* Storage may be disabled. */ }
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
export function setLocale(patch: Partial<Preferences>) {
  state = { ...state, ...patch };
  document.documentElement.lang = state.ui_language;
  document.title = state.ui_language === 'uk' ? 'Still — Простір для себе' : 'Still — A little space for yourself';
  try { localStorage.setItem('still-ui-language', state.ui_language); } catch { /* Optional guest preference. */ }
  listeners.forEach(fn => fn());
}
export function useLocale() { return useSyncExternalStore(subscribe, () => state); }
export const locale = () => state.ui_language;
export function t(key: string): string { return state.ui_language === 'uk' ? key.replace(key.trim(), (uk as Record<string, string>)[key.trim()] ?? key.trim()) : key; }
setLocale({});
