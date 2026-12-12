export const categories = ['Finance', 'Mathematics & Statistics', 'Quantitative Finance & Trading', 'Medicine & Health'] as const
export const readingStates = ['Unread', 'Reading', 'Read'] as const
export const sources = ['Not Downloaded', 'Open Access', 'University Access', 'Publisher Website', 'External Source', 'Other'] as const
export type Category = typeof categories[number]
export type Reading = typeof readingStates[number]
export type DownloadSource = typeof sources[number]
export type Theme = 'light' | 'dark' | 'system'

export interface Tracking {
  downloaded: boolean
  download_source: DownloadSource
  reading: Reading
  bookmarked: boolean
  first_download: string | null
  latest_download: string | null
  started_reading: string | null
  completed_reading: string | null
  category_override: Category | null
}
export interface Publication extends Tracking {
  id: string
  title: string
  authors: string[] | null
  type: 'Paper' | 'Book'
  category: Category
  publication_year: number | null
  publication_date: string | null
  journal: string | null
  publisher: string | null
  citations: number | null
  citations_per_year: number | null
  fwci: number | null
  percentile: number | null
  impact: string
  is_oa: boolean | null
  oa_status: string | null
  doi: string | null
  source_provider: string
  cohort: string | null
}
export interface Detail extends Publication {
  abstract: string | null
  topics: string[] | null
  isbn: string[] | null
  issn: string[] | null
  edition: string | null
  language: string | null
  license: string | null
  references: number | null
  source_category: Category
  source_type: string | null
  raw_type: string | null
  official_url: string | null
  oa_pdf_url: string | null
  openalex_id: string | null
  versions: { id?: string; doi?: string; openalex_id?: string; relation: string }[]
  first_collected: string
  last_updated: string
}
export interface Results { items: Publication[]; total: number; page: number; size: number }
export interface Settings {
  start_year: number
  library_url: string
  theme: Theme
  openalex_key_configured: boolean
}
export interface Job {
  id: string
  mode: 'historical' | 'incremental' | 'refresh'
  categories: Category[]
  start_year: number
  end_year: number
  status: string
  created_at: string
  updated_at: string
  completed_at: string | null
  processed: number
  inserted: number
  updated: number
  duplicates: number
  failed: number
  checkpoint: string | null
  message: string | null
  scope: string | null
  position: number
  scope_count: number
}
export interface SyncState { jobs: Job[]; remaining: number | null; resets_at: string | null; key_configured: boolean }

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, init)
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    const message = typeof error?.detail === 'string' ? error.detail
      : Array.isArray(error?.detail) ? error.detail.map((issue: { msg: string }) => issue.msg).join('. ')
      : 'Request failed (' + response.status + ').'
    throw new Error(message)
  }
  return response.json()
}

export function json(method: string, value: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) }
}
export function displayNumber(value: number | null | undefined, decimals = 0) {
  return value == null ? 'N/A' : value.toLocaleString(undefined, { maximumFractionDigits: decimals })
}
export function displayDate(value?: string | null) {
  if (!value) return '—'
  const date = value.length === 10 ? new Date(value + 'T00:00:00') : new Date(value)
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date)
}
export function displayTime(value?: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}
export const libraryDefault = 'https://ut.mapmyaccess.com/'
export const doiLink = (doi: string) => 'https://doi.org/' + doi.split('/').map(encodeURIComponent).join('/')
