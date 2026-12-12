import { defineConfig, devices } from '@playwright/test'

const localPython = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const python = process.env.RESEARCH_PYTHON ?? localPython

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:8766',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE },
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 960 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'], defaultBrowserType: 'chromium' } },
  ],
  webServer: {
    command: '"' + python + '" scripts/e2e_server.py',
    cwd: '..',
    url: 'http://127.0.0.1:8766',
    timeout: 20000,
    reuseExistingServer: false,
    env: { OPENALEX_API_KEY: '' },
  },
})
