import { defineConfig } from '@playwright/test';
import { existsSync } from 'node:fs';

/** Full-stack browser tests: real front (API mode), real FastAPI + PostgreSQL and a scripted
 * stand-in for the Gemini API. Needs PostgreSQL reachable at E2E_DATABASE_URL (default: the
 * development server on localhost:5432; the `clinia_e2e` database is recreated on every run). */
const localChrome = process.env.CLINIA_CHROME_PATH || (existsSync('/usr/bin/google-chrome') ? '/usr/bin/google-chrome' : undefined);
const api = 'http://localhost:8001/api/v1';
export default defineConfig({
  testDir: './tests/e2e-api',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report-api' }]],
  outputDir: 'test-results-api',
  use: {
    baseURL: 'http://localhost:3100',
    browserName: 'chromium',
    viewport: { width: 1440, height: 1000 },
    locale: 'pt-BR',
    timezoneId: 'America/Recife',
    colorScheme: 'light',
    launchOptions: localChrome ? { executablePath: localChrome } : {},
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  // Never reuse servers: the database is recreated and the front is built for this API URL.
  webServer: [
    { command: 'node tests/e2e-api/fake-gemini.mjs', url: 'http://localhost:8099', reuseExistingServer: false, timeout: 20_000 },
    { command: 'bash tests/e2e-api/start-backend.sh', url: `${api}/health`, reuseExistingServer: false, timeout: 180_000 },
    { command: 'npm run build && npx next start --port 3100', url: 'http://localhost:3100/inicio', reuseExistingServer: false, timeout: 240_000, env: { NEXT_PUBLIC_DATA_SOURCE: '', NEXT_PUBLIC_API_URL: api } },
  ],
});
