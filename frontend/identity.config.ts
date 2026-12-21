import { defineConfig } from '@playwright/test'

const baseURL = 'https://127.0.0.1:8412'
export default defineConfig({
  testMatch: [
    '**/tests/identity.spec.ts',
    '**/tests/resources.spec.ts',
    '**/tests/operations.spec.ts',
  ],
  // These journeys share an installation; changing the group requirement affects booking forms.
  workers: 1,
  use: { baseURL, ignoreHTTPSErrors: true, viewport: { width: 360, height: 720 } },
  webServer: {
    command: 'uv run --locked --directory ../backend python -m scripts.identity_server',
    url: `${baseURL}/healthz`,
    ignoreHTTPSErrors: true,
  },
})
