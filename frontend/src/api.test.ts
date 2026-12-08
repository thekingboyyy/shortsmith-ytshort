import { afterEach, expect, it, vi } from 'vitest';
import { api } from './api';

afterEach(() => vi.unstubAllGlobals());
it('sends the session-bound CSRF token for mutations', async () => {
  document.cookie = 'shortsmith_csrf=test-token';
  const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ ok: true }) });
  vi.stubGlobal('fetch', fetch);
  await api('/api/jobs/id/cancel', { method: 'POST' });
  expect(fetch.mock.calls[0][1].headers['X-CSRF-Token']).toBe('test-token');
});
it('shows API validation errors without rendering response markup', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 409, json: async () => ({ detail: 'Job changed' }) }));
  await expect(api('/api/jobs/id')).rejects.toThrow('Job changed');
});
