import { test, expect } from '@playwright/test';
import path from 'node:path';
import { readFileSync } from 'node:fs';

// Isolated editor integration: real browser video decoding, mocked service responses.
test('selection playback, metadata regeneration, thumbnail design and export options', async ({ page }) => {
  const clip = { id: '1', title: 'Garden ideas', description: 'A garden discussion', reason: 'Useful advice', score: 80, start: 1, end: 6, duration: 5, url: '/api/jobs/editor/clips/1' };
  const job = { id: 'editor', name: 'Editor test video', created_at: new Date().toISOString(), status: 'completed', stage: 'completed', progress: 100, message: 'Ready', clips: [clip], metadata: { duration: 40 }, options: { duration: 30, clip_count: 1 } };
  const health = { status: 'ready', queue: true, workers: 1, ffmpeg: true, ffprobe: true, storage_ready: true, storage: 'local', llm: true, max_upload_mb: 2048, max_video_seconds: 7200 };
  let rendered: Record<string, unknown> = {};
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/source') || url.pathname === clip.url) {
      const data = readFileSync(path.resolve('tests/fixtures/fixture.mp4'));
      const range = route.request().headers()['range']?.match(/bytes=(\d+)-(\d*)/);
      const start = range ? Number(range[1]) : 0;
      const end = range?.[2] ? Math.min(Number(range[2]), data.length - 1) : data.length - 1;
      return route.fulfill({ status: range ? 206 : 200, contentType: 'video/mp4', headers: { 'Accept-Ranges': 'bytes', 'Content-Length': String(end - start + 1), ...(range ? { 'Content-Range': `bytes ${start}-${end}/${data.length}` } : {}) }, body: data.subarray(start, end + 1) });
    }
    if (url.pathname.endsWith('/auth/me')) return route.fulfill({ json: { auth_enabled: false, user: { id: 'local', username: 'Local studio', role: 'admin' } } });
    if (url.pathname === '/api/health') return route.fulfill({ json: health });
    if (url.pathname === '/api/jobs') return route.fulfill({ json: [job] });
    if (url.pathname === '/api/events') return route.fulfill({ contentType: 'text/event-stream', body: `event: jobs\ndata: ${JSON.stringify([job])}\n\n` });
    if (url.pathname.endsWith('/editor')) return route.fulfill({ json: { words: [{ start: 1, end: 5, word: 'Garden discussion' }], word_edits: {}, options: { reframe: 'center' } } });
    if (url.pathname.endsWith('/metadata')) {
      expect(route.request().postDataJSON()).toEqual({ start: 2, end: 5 });
      return route.fulfill({ json: { title: 'Better garden habits', description: 'A thoughtful discussion of garden care.' } });
    }
    if (url.pathname.endsWith('/thumbnail')) return route.fulfill({ json: { saved: true } });
    if (url.pathname.endsWith('/render')) { rendered = route.request().postDataJSON(); return route.fulfill({ status: 202, json: job }); }
    return route.fulfill({ status: 404, json: { detail: 'Missing test route' } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: /My library/i }).click();
  await page.getByRole('button', { name: /Editor test video/ }).click();
  await page.getByRole('button', { name: 'Edit clip', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Render this clip' })).toBeEnabled();
  await page.getByLabel('Start time (seconds)', { exact: true }).fill('2');
  await page.getByLabel('End time (seconds)', { exact: true }).fill('5');
  const video = page.locator('.preview-stage video');
  await expect.poll(() => video.evaluate(v => (v as HTMLVideoElement).readyState)).toBeGreaterThanOrEqual(2);
  await page.getByRole('button', { name: 'Play selection', exact: true }).click();
  await expect.poll(() => video.evaluate(v => (v as HTMLVideoElement).currentTime), { timeout: 8000 }).toBeGreaterThan(2.1);
  await expect.poll(() => video.evaluate(v => (v as HTMLVideoElement).paused), { timeout: 8000 }).toBe(true);
  expect(await video.evaluate(v => (v as HTMLVideoElement).currentTime)).toBeLessThanOrEqual(5);
  await page.getByRole('button', { name: 'Generate both with AI' }).click();
  await expect(page.getByLabel('Title', { exact: true })).toHaveValue('Better garden habits');
  await page.getByRole('combobox', { name: 'Aspect ratio', exact: true }).selectOption('1:1');
  await page.getByRole('dialog', { name: 'Shape your story' }).evaluate(el => { el.scrollTop = 0; });
  await page.screenshot({ path: 'test-results/expanded-editor.png' });
  await page.getByRole('button', { name: 'Open thumbnail generator' }).click();
  await expect(page.getByRole('button', { name: 'Use this thumbnail' })).toBeEnabled();
  await page.getByLabel('Thumbnail text (optional)').fill('GROW SOMETHING GOOD');
  await page.getByRole('combobox', { name: 'Style', exact: true }).selectOption('banner');
  await page.getByRole('button', { name: 'Select thumbnail 3', exact: true }).click();
  await page.getByRole('dialog', { name: 'Find your cover frame' }).evaluate(el => { el.scrollTop = 0; });
  await page.screenshot({ path: 'test-results/thumbnail-studio.png' });
  const download = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download JPEG', exact: true }).click();
  expect(await (await download).failure()).toBeNull();
  await page.getByRole('button', { name: 'Use this thumbnail', exact: true }).click();
  await expect(page.getByAltText('Selected thumbnail')).toBeVisible();
  await page.getByText('Export settings', { exact: true }).click();
  await page.getByRole('combobox', { name: 'Format', exact: true }).selectOption('webm');
  await page.getByRole('button', { name: 'Render this clip' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(rendered).toMatchObject({ start: 2, end: 5, aspect_ratio: '1:1', export_format: 'webm', title: 'Better garden habits' });
});




