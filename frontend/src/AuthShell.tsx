import { useEffect, useState } from 'react';
import type { ReactNode, FormEvent } from 'react';
import { api } from './api';
import { ThemeSelect } from './ThemeSelect';

export type User = { id: string; username: string; role: 'admin' | 'editor' | 'viewer' };
export function AuthShell({ children }: { children: (user: User) => ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  async function refresh() {
    try { const result = await api<{ user: User | null }>('/api/auth/me'); setUser(result.user); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Studio unavailable'); }
    finally { setLoading(false); }
  }
  useEffect(() => { void refresh(); const expired = () => setUser(null); window.addEventListener('shortsmith:unauthorized', expired); return () => window.removeEventListener('shortsmith:unauthorized', expired); }, []);
  async function login(event: FormEvent) {
    event.preventDefault(); setLoading(true); setError('');
    try { await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) }); setPassword(''); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Login failed'); }
    finally { setLoading(false); }
  }
  if (user) return children(user);
  return <div className="login-shell"><ThemeSelect/><form className="panel login-card editor-fields" onSubmit={e => void login(e)}><span className="eyebrow">SHORTSMITH</span><h1>Your studio awaits.</h1><p>Sign in to your private video workspace.</p><label>Username<input autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} required/></label><label>Password<input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required/></label>{error && <p role="alert">{error}</p>}<button className="primary-button" disabled={loading}>{loading ? 'Connecting…' : 'Sign in'}</button></form></div>;
}
