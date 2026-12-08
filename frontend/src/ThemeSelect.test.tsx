import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ThemeSelect } from './ThemeSelect';

afterEach(() => { localStorage.clear(); vi.unstubAllGlobals(); });

it('follows system changes until an explicit theme is chosen, and persists it', () => {
  let listener = () => {};
  const media = { matches: true, addEventListener: vi.fn((_, callback) => { listener = callback; }), removeEventListener: vi.fn() };
  vi.stubGlobal('matchMedia', () => media);
  const { unmount } = render(<ThemeSelect/>);
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(screen.getByRole('button', { name: 'System theme' })).toHaveAttribute('aria-pressed', 'true');
  media.matches = false; listener();
  expect(document.documentElement.dataset.theme).toBe('light');
  fireEvent.click(screen.getByRole('button', { name: 'Dark theme' }));
  expect(localStorage.getItem('shortsmith-theme')).toBe('dark');
  listener();
  expect(document.documentElement.dataset.theme).toBe('dark');
  unmount();
  expect(media.removeEventListener).toHaveBeenCalled();
});

it('recovers from an invalid saved preference', () => {
  localStorage.setItem('shortsmith-theme', 'invalid');
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
  render(<ThemeSelect/>);
  expect(screen.getByRole('button', { name: 'System theme' })).toHaveAttribute('aria-pressed', 'true');
  expect(document.documentElement.dataset.theme).toBe('light');
});
