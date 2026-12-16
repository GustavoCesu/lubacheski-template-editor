import { defineConfig } from '@playwright/test';

// E2E for the template pipeline editor.
// - Vite dev server serves the TypeScript app (web/).
// - The Python microservice (server/) is started too: background removal and
//   PSD→PNG conversion are exercised for real, with the actual example files.
export default defineConfig({
  testDir: './tests/e2e',
  timeout: 120_000,
  expect: { timeout: 20_000 },
  use: {
    baseURL: 'http://127.0.0.1:5173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command: 'npm run dev -- --strictPort',
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: true,
      timeout: 120_000,
    },
    {
      command: 'python -m uvicorn main:app --port 8001 --app-dir ../server',
      url: 'http://127.0.0.1:8001/api/health',
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
