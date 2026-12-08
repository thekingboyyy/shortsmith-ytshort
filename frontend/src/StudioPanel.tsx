import { useEffect, useRef, useState } from 'react';
import { api } from './api';
import type { User } from './AuthShell';
import { ServiceChecks } from './ServiceChecks';
import type { ServiceHealth } from './ServiceChecks';

type Account = User & { enabled: boolean };
type Summary = { states: Record<string, number>; failure_rate: number; requeues: number; processing_seconds: number; recent_errors: { id: string; reason: string }[] };
export function StudioPanel({ user }: { user: User }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [health, setHealth] = useState<ServiceHealth | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [users, setUsers] = useState<Account[]>([]);
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('editor');
  const [error, setError] = useState('');
  async function refresh() {
    setError('');
    try { setHealth(await api<ServiceHealth>('/api/health')); } catch { setHealth(null); }
    try { setSummary(await api<Summary>('/api/queue')); if (user.role === 'admin' && user.id !== 'local') setUsers(await api<Account[]>('/api/auth/users')); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load studio'); }
  }
  useEffect(() => { if (dialog.current?.open) void refresh(); }, [user.id]); // refreshed explicitly when opened
  async function create() {
    try { await api('/api/auth/users', { method: 'POST', body: JSON.stringify({ username: name, password, role }) }); setName(''); setPassword(''); setError(''); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not create account'); }
  }
  async function change(account: Account, nextRole: string, enabled: boolean) {
    try { await api(`/api/auth/users/${account.id}`, { method: 'PATCH', body: JSON.stringify({ role: nextRole, enabled }) }); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not update account'); }
  }
  return <><button className="text-button" onClick={() => { dialog.current?.showModal(); void refresh(); }}>Studio status</button><dialog ref={dialog} className="clip-editor" aria-label="Studio status and accounts"><header><h2>Studio status</h2><button aria-label="Close studio status" onClick={() => dialog.current?.close()}>×</button></header>
    <ServiceChecks health={health}/>
    {summary && <div className="editor-fields"><p>{Object.entries(summary.states).map(([state, count]) => `${count} ${state}`).join(' · ') || 'No jobs yet'}</p><p>{(summary.failure_rate * 100).toFixed(1)}% failure rate · {summary.requeues} requeues · {summary.processing_seconds.toFixed(1)}s recorded processing time</p>{summary.recent_errors.map(e => <p key={e.id}>{e.id.slice(0, 8)}: {e.reason}</p>)}</div>}
    {user.role === 'admin' && user.id !== 'local' && <><h3>Accounts</h3><div className="editor-fields">{users.map(account => <div className="account-row" key={account.id}><span>{account.username}<small> · {account.id}</small></span><select aria-label={`Role for ${account.username}`} value={account.role} onChange={e => void change(account, e.target.value, account.enabled)}>{['viewer', 'editor', 'admin'].map(v => <option key={v}>{v}</option>)}</select><button onClick={() => void change(account, account.role, !account.enabled)}>{account.enabled ? 'Disable' : 'Enable'}</button></div>)}<label>New username<input value={name} onChange={e => setName(e.target.value)}/></label><label>New password (12+ characters)<input type="password" value={password} onChange={e => setPassword(e.target.value)}/></label><label>Role<select value={role} onChange={e => setRole(e.target.value)}>{['editor', 'viewer', 'admin'].map(v => <option key={v}>{v}</option>)}</select></label><button className="primary-button" disabled={!name || password.length < 12} onClick={() => void create()}>Create account</button></div></>}
    {error && <p role="alert">{error}</p>}<button className="text-button" onClick={() => void refresh()}>Refresh status</button>
    {user.id !== 'local' && <button className="dark-button" onClick={() => void api('/api/auth/logout', { method: 'POST' }).then(() => window.location.reload())}>Sign out {user.username}</button>}
  </dialog></>;
}
