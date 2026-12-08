import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests', timeout: 1_200_000, expect: { timeout: 30_000 }, workers: 1,
  // Branded Chrome includes the H.264/AAC codecs used by exported MP4s.
  use: { channel: 'chrome', baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:3150', trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  reporter: [['list'], ['html', { open: 'never' }]],
});
