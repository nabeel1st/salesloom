import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';

/** What the person chose; `system` follows the operating system's light / dark setting. */
export type ThemePreference = 'light' | 'dark' | 'system';
/** What is on screen. */
export type ThemeMode = 'light' | 'dark';

interface ThemeContextValue {
  /** The applied theme. */
  theme: ThemeMode;
  preference: ThemePreference;
  setPreference: (preference: ThemePreference) => void;
  /** Switches to the opposite of the applied theme (an explicit choice, no longer `system`). */
  toggleTheme: () => void;
}

/** Shared with the inline script in index.html, which applies the theme before the first paint. */
export const THEME_STORAGE_KEY = 'rfp_studio_theme';
const ThemeContext = createContext<ThemeContextValue | null>(null);
const darkQuery = () => window.matchMedia('(prefers-color-scheme: dark)');

function readPreference(): ThemePreference {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved;
  } catch {}
  return 'system';
}

const resolve = (preference: ThemePreference): ThemeMode =>
  preference === 'system' ? (darkQuery().matches ? 'dark' : 'light') : preference;

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<ThemePreference>(readPreference);
  const [theme, setTheme] = useState<ThemeMode>(() => resolve(readPreference()));

  // apply and remember; while on `system`, follow the OS when it changes
  useEffect(() => {
    const apply = () => {
      const next = resolve(preference);
      setTheme(next);
      document.documentElement.dataset.theme = next;
    };
    apply();
    try {
      localStorage.setItem(THEME_STORAGE_KEY, preference);
    } catch {}
    if (preference !== 'system') return;
    const query = darkQuery();
    query.addEventListener('change', apply);
    return () => query.removeEventListener('change', apply);
  }, [preference]);

  const setPreference = useCallback((next: ThemePreference) => setPreferenceState(next), []);
  const toggleTheme = useCallback(() => setPreferenceState(theme === 'dark' ? 'light' : 'dark'), [theme]);

  return (
    <ThemeContext.Provider value={{ theme, preference, setPreference, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error('useTheme must be used inside ThemeProvider');
  }
  return ctx;
}
