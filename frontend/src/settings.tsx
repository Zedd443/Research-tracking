import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDownToLine, Database, Upload } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, json, type Settings } from './api'
import { Dialog, External, Failure, Loading, Notice, PageTitle } from './ui'

export default function SettingsPage() {
  const cache = useQueryClient()
  const [restoreOpen, setRestoreOpen] = useState(false)
  const query = useQuery({ queryKey: ['settings'], queryFn: () => api<Settings>('/settings') })
  const update = useMutation({
    mutationFn: (payload: unknown) => api<Settings>('/settings', json('PATCH', payload)),
    onSuccess: value => cache.setQueryData(['settings'], value),
  })
  const restore = useMutation({
    mutationFn: (payload: FormData) => api<{ restored: number }>('/restore', { method: 'POST', body: payload }),
    onSuccess: () => { cache.invalidateQueries(); setRestoreOpen(false) },
  })
  const settings = query.data
  return <>
    <PageTitle title="Settings" description="Manage metadata sources, display preferences, and personal backups." />
    <Failure error={query.error} />{query.isPending && <Loading />}
    {settings && <div className="settings-grid">
      <section className="panel detail-section">
        <h2>Preferences</h2>
        <form className="form" key={[settings.start_year, settings.library_url, settings.theme].join('|')} onSubmit={event => {
          event.preventDefault()
          const data = new FormData(event.currentTarget)
          update.mutate({ start_year: Number(data.get('year')), library_url: data.get('portal'), theme: data.get('theme') })
        }}>
          <label>Default collection start year<input name="year" type="number" min="1" max={new Date().getFullYear()} required defaultValue={settings.start_year} /></label>
          <label>University library URL<input name="portal" type="url" required defaultValue={settings.library_url} /></label>
          <label>Appearance<select name="theme" defaultValue={settings.theme}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
          <Failure error={update.error} />{update.isSuccess && <Notice>Preferences saved.</Notice>}
          <button className="button primary" disabled={update.isPending}>Save preferences</button>
        </form>
      </section>
      <section className="panel detail-section">
        <h2>Data sources</h2>
        <div className="source-list">
          <div><strong>OpenAlex</strong><span className={'pill ' + (settings.openalex_key_configured ? 'open' : 'neutral')}>{settings.openalex_key_configured ? 'Key configured' : 'Free key needed for sync'}</span></div>
          <p className="muted">For bulk collection, set <code>OPENALEX_API_KEY</code> in <code>.env</code> using a free OpenAlex account with no prepaid balance, then restart the app.</p>
          <External href="https://openalex.org/settings/api">OpenAlex API settings</External>
          <div><strong>Crossref</strong><span className="pill neutral">Public API</span></div>
          <p className="muted">Used when a manual identifier lookup needs verification or missing metadata.</p>
        </div>
      </section>
      <section className="panel detail-section wide">
        <h2>Backup and export</h2>
        <p className="muted">A personal backup includes settings, tracking, manually added records, and the metadata needed to restore tracked publications.</p>
        <div className="actions">
          <a className="button" href="/api/backup"><ArrowDownToLine size={16} /> Download personal backup</a>
          <button className="button" onClick={() => { restore.reset(); setRestoreOpen(true) }}><Upload size={16} /> Restore backup</button>
          <a className="button" href="/api/export/csv?scope=library"><ArrowDownToLine size={16} /> Export tracking CSV</a>
          <a className="button" href="/api/export/parquet"><Database size={16} /> Export catalog Parquet</a>
        </div>
        {restore.isSuccess && <Notice>Backup restored. {restore.data.restored} publication records processed.</Notice>}
        <p className="muted backup-note">For a full catalog refresh or an older year, use <Link className="text-link" to="/sync">Metadata Sync</Link>.</p>
      </section>
    </div>}
    {restoreOpen && <Dialog title="Restore personal backup" close={() => setRestoreOpen(false)}>
      <form className="form" onSubmit={event => { event.preventDefault(); restore.mutate(new FormData(event.currentTarget)) }}>
        <p className="muted">Restore merges tracking with the current records and applies the backup’s settings.</p>
        <label>Backup JSON<input name="file" type="file" accept=".json,application/json" required /></label>
        <Failure error={restore.error} />
        <footer><button type="button" className="button" onClick={() => setRestoreOpen(false)}>Cancel</button><button className="button primary" disabled={restore.isPending}>Restore backup</button></footer>
      </form>
    </Dialog>}
  </>
}
