import { test, expect } from '@playwright/test'

test('manual import, external tracking, bookmarks and direct navigation', async ({ page }, info) => {
  const title = 'Test applied probability ' + info.project.name
  await page.goto('/search')
  await expect(page.getByRole('heading', { name: 'Publication search' })).toBeVisible()
  await page.getByRole('button', { name: 'Add publication' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Import by').selectOption('manual')
  await dialog.getByLabel('Title', { exact: true }).fill(title)
  await dialog.getByLabel('Primary category').selectOption('Mathematics & Statistics')
  await dialog.getByLabel('Publication year').fill('2024')
  await dialog.getByRole('button', { name: 'Add publication' }).click()
  await expect(page.getByRole('heading', { name: title })).toBeVisible()
  const details = page.url()
  await page.getByLabel('Download source').selectOption('External Source')
  await page.getByLabel('Reading status').selectOption('Reading')
  await page.getByRole('button', { name: 'Save tracking' }).click()
  await expect(page.getByText('Tracking saved.')).toBeVisible()
  await page.getByRole('button', { name: 'Mark as Read' }).click()
  await expect(page.getByLabel('Reading status')).toHaveValue('Read')
  await page.getByRole('button', { name: 'Bookmark publication' }).click()
  await expect(page.getByRole('button', { name: 'Remove bookmark' })).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Download source')).toHaveValue('External Source')
  await expect(page.getByLabel('Reading status')).toHaveValue('Read')
  await expect(page.getByRole('button', { name: 'Remove bookmark' })).toBeVisible()

  await page.goto('/bookmarks')
  await expect(page.getByRole('heading', { name: 'Bookmarks' })).toBeVisible()
  await page.getByRole('link', { name: title }).click()
  await expect(page).toHaveURL(details)
  await page.goBack()
  await expect(page).toHaveURL(/\/bookmarks$/)
  await page.goForward()
  await expect(page.getByRole('heading', { name: title })).toBeVisible()

  await page.goto('/library?reading=Read&downloaded=true')
  await expect(page.getByRole('link', { name: title })).toBeVisible()
  const popup = page.waitForEvent('popup')
  await page.getByRole('row').filter({ hasText: title }).getByRole('link', { name: 'Open publication in a new tab' }).click()
  const newTab = await popup
  await expect(newTab.getByRole('heading', { name: title })).toBeVisible()
  await newTab.close()
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
  await page.getByLabel('Appearance').selectOption('dark')
  await page.getByRole('button', { name: 'Save preferences' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.goto('/sync')
  await expect(page.getByRole('heading', { name: 'Metadata Sync', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start new sync' })).toBeDisabled()
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await expect(page.getByText('Recent reading activity')).toBeVisible()
  await page.getByRole('button', { name: 'Switch to light mode' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.screenshot({ path: info.outputPath('overview.png'), fullPage: true })
})

test('debounced search, filters, pagination and bulk edits at the viewport', async ({ page, request }, info) => {
  const prefix = 'Browser fixture ' + info.project.name
  const fixture = 'title,year,doi\n' + Array.from({ length: 31 }, (_, index) =>
    prefix + ' ' + index + ',2022,10.7777/' + info.project.name + '-' + index,
  ).join('\n')
  const imported = await request.post('/api/import/csv?category=Finance&type=Paper', {
    multipart: { file: { name: 'test.csv', mimeType: 'text/csv', buffer: Buffer.from(fixture) } },
  })
  expect((await imported.json()).accepted).toBe(31)
  await page.goto('/search')
  if (info.project.name === 'mobile') {
    await page.getByRole('button', { name: 'Toggle navigation' }).click()
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
    await page.getByRole('button', { name: 'Close navigation' }).click({ position: { x: 360, y: 60 } })
  } else {
    await page.getByRole('button', { name: 'Hide sidebar' }).click()
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeHidden()
    await page.reload()
    await expect(page.getByRole('button', { name: 'Show sidebar' })).toBeVisible()
    await page.getByRole('button', { name: 'Show sidebar' }).click()
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  }
  await page.getByRole('textbox', { name: 'Search publications' }).fill(prefix)
  await expect(page).toHaveURL(/q=Browser\+fixture/)
  await expect(page.getByText('31 publications', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Filters' }).click()
  await expect(page.getByRole('dialog', { name: 'Filter publications' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('filters.png'), fullPage: true })
  await page.getByLabel('Primary category').selectOption('Finance')
  await page.getByLabel('From year').fill('2022')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page).toHaveURL(/category=Finance/)
  await expect(page.getByText('31 publications', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Next page' }).click()
  await expect(page).toHaveURL(/page=2/)
  await expect(page.getByText('Page 2 of 2')).toBeVisible()
  await expect(page.getByRole('row')).toHaveCount(7)
  await page.reload()
  await expect(page.getByRole('row')).toHaveCount(7)
  await page.getByRole('checkbox', { name: 'Select all on this page' }).check()
  await page.getByRole('button', { name: 'Update tracking' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Reading status').selectOption('Read')
  await dialog.getByRole('button', { name: 'Save tracking' }).click()
  await expect(page.getByText('6 publications updated.')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('link', { name: 'Export CSV' }).click()
  expect((await download).suggestedFilename()).toBe('research-tracking.csv')
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page).not.toHaveURL(/category=/)
  await expect(page.getByText('Page 1 of 2')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  )
  await page.screenshot({ path: info.outputPath('search.png'), fullPage: true })
})

test('paused sync offers to resume the saved job', async ({ page }) => {
  const timestamp = '2026-12-14T16:52:00Z'
  const job = {
    id: 'saved-job', status: 'paused', mode: 'historical', categories: ['Finance'],
    start_year: 2020, end_year: 2026, created_at: timestamp, checkpoint: timestamp,
    position: 0, scope_count: 28, processed: 200, inserted: 185, updated: 0, duplicates: 0, failed: 0,
  }
  await page.route('**/api/sync', route => route.fulfill({
    json: { jobs: [job], remaining: 0.9998, resets_at: '2026-12-15T00:00:00Z', key_configured: true },
  }))
  await page.route('**/api/sync/saved-job/resume', route => route.fulfill({ json: { ...job, status: 'running' } }))
  await page.goto('/sync')
  await expect(page.getByRole('heading', { name: 'OpenAlex daily free API quota' })).toBeVisible()
  await expect(page.getByText('$0.9998 remaining')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Unfinished synchronization' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start new sync' })).toBeEnabled()
  const resumed = page.waitForRequest(request => request.url().endsWith('/api/sync/saved-job/resume'))
  await page.getByRole('button', { name: 'Resume from checkpoint' }).click()
  expect((await resumed).method()).toBe('POST')
})
