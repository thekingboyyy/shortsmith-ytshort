import { useEffect, useState } from 'react';
import { Monitor, Moon, Sun } from 'lucide-react';

type Theme = 'system' | 'light' | 'dark';
const choices = [{ value: 'light', label: 'Light', Icon: Sun }, { value: 'dark', label: 'Dark', Icon: Moon }, { value: 'system', label: 'System', Icon: Monitor }] as const;
function savedTheme(): Theme {
  try { const value = localStorage.getItem('shortsmith-theme'); return value === 'light' || value === 'dark' ? value : 'system'; }
  catch { return 'system'; }
}

export function ThemeSelect() {
  const [theme, setTheme] = useState<Theme>(savedTheme);
  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)');
    const apply = () => { document.documentElement.dataset.theme = theme === 'system' ? media.matches ? 'dark' : 'light' : theme; };
    apply();
    try { localStorage.setItem('shortsmith-theme', theme); } catch { /* Private browser storage may be unavailable. */ }
    media.addEventListener('change', apply);
    return () => media.removeEventListener('change', apply);
  }, [theme]);
  return <div className="theme-picker" role="group" aria-label="Color theme">{choices.map(({ value, label, Icon }) => <button key={value} type="button" aria-label={`${label} theme`} aria-pressed={theme === value} title={value === 'system' ? 'Follow your device appearance' : `${label} appearance`} onClick={() => setTheme(value)}><Icon size={14}/><span>{label}</span></button>)}</div>;
}
