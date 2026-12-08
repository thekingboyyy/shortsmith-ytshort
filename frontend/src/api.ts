export function csrfToken() {
  return document.cookie.split('; ').find(item => item.startsWith('shortsmith_csrf='))?.split('=')[1] ?? '';
}

export async function api<T>(url: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(url, { ...init, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken(), ...init.headers } });
  if (response.status === 401) window.dispatchEvent(new Event('shortsmith:unauthorized'));
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${response.status})`);
  return data as T;
}

