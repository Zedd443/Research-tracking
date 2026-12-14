import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDownUp, Clock, Pause, Play, Settings2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, categories, displayNumber, displayTime, json, type Job, type Settings, type SyncState } from './api'
import { Failure, Loading, Notice, PageTitle } from './ui'

const modes = { historical: 'Historical collection / backfill', incremental: 'Recent publication update', refresh: 'Refresh citation counts' }
const statusLabels: Record<string, string> = { running: 'Running', completed: 'Completed', paused: 'Paused', quota: 'Free budget reached', failed: 'Interrupted' }
const canResume = (job: Job) => ['paused', 'failed', 'quota'].includes(job.status)
const fields = [['processed', 'Processed'], ['inserted', 'Inserted'], ['updated', 'Updated'], ['duplicates', 'Duplicates identified'], ['failed', 'Failed requests']] as const

function Checkpoint({ job, act, pending }: { job: Job; act: (job: Job, action: string) => void; pending: boolean }) {
  return <div className="job-detail">
    <div className="job-heading"><div><h3>{modes[job.mode]}</h3><p className="muted">{job.start_year}–{job.end_year} · {job.categories.join(', ')}</p></div>
      <span className={'pill ' + (job.status === 'completed' ? 'open' : 'neutral')}>{statusLabels[job.status] ?? job.status}</span>
    </div>
    {job.scope && <p>{job.scope}</p>}
    {job.scope_count > 0 ? <div className="progress-control">
      <progress aria-label="Completed synchronization scopes" max={job.scope_count} value={job.position} /><span>{job.position} / {job.scope_count} date scopes complete</span>
    </div> : job.status === 'running' && <progress aria-label="Citation refresh in progress" />}
    <dl className="job-counts">{fields.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{displayNumber(job[key])}</dd></div>)}</dl>
    <p className="checkpoint"><Clock size={16} /> Last saved checkpoint {displayTime(job.checkpoint)}</p>
    {job.message && <Notice>{job.message}</Notice>}
    {job.status === 'running' ? <button className="button" disabled={pending} onClick={() => act(job, 'pause')}><Pause size={16} /> Pause</button>
      : canResume(job) && <button className="button" disabled={pending} onClick={() => act(job, 'resume')}><Play size={16} /> Resume from checkpoint</button>}
  </div>
}

export default function SyncPage() {
  const cache = useQueryClient()
  const [mode, setMode] = useState<Job['mode']>('historical')
  const settings = useQuery({ queryKey: ['settings'], queryFn: () => api<Settings>('/settings') })
  const state = useQuery({ queryKey: ['sync'], queryFn: () => api<SyncState>('/sync'), refetchInterval: 1800, staleTime: 0 })
  const running = state.data?.jobs.find(job => job.status === 'running')
  const latest = running ?? state.data?.jobs.find(canResume) ?? state.data?.jobs[0]
  const active = Boolean(running)
  const start = useMutation({
    mutationFn: (payload: unknown) => api<Job>('/sync', json('POST', payload)),
    onSuccess: () => { cache.invalidateQueries({ queryKey: ['sync'] }); cache.invalidateQueries({ queryKey: ['overview'] }) },
  })
  const control = useMutation({
    mutationFn: ({ id, action }: { id: string; action: string }) => api<Job>('/sync/' + id + '/' + action, { method: 'POST' }),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['sync'] }),
  })
  const act = (job: Job, action: string) => control.mutate({ id: job.id, action })
  const year = new Date().getFullYear()
  return <>
    <PageTitle title="Metadata Sync" description="Collect OpenAlex metadata and refresh citation counts for your local catalog." />
    <Failure error={state.error || settings.error} />
    {state.isPending && <Loading />}
    {state.data && !state.data.key_configured && <Notice><span>A free OpenAlex key is required for synchronization.</span><Link className="button" to="/settings"><Settings2 size={16} /> Open settings</Link></Notice>}
    <div className="settings-grid sync-grid">
      <section className="panel detail-section">
        <h2>Start a new synchronization</h2>
        <form className="form" key={settings.data?.start_year} onSubmit={event => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          const selected = form.getAll('categories')
          if (!selected.length) {
            const box = event.currentTarget.querySelector<HTMLInputElement>('input[name=categories]')
            box?.setCustomValidity('Select at least one category.')
            box?.reportValidity()
            return
          }
          start.mutate({ mode, categories: selected, start_year: Number(form.get('start')), end_year: Number(form.get('end')) })
        }}>
          <label>Mode<select value={mode} onChange={event => setMode(event.target.value as Job['mode'])}>
            {Object.entries(modes).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select></label>
          {mode === 'incremental' && <p className="muted">Revisits the last 120 days of publication dates within the selected range. Use backfill for older publications indexed more recently.</p>}
          {mode === 'refresh' && <p className="muted">Updates records already in the catalog in the selected category and year range.</p>}
          <div className="form-grid dates" key={mode}>
            <label>From year<input name="start" type="number" min="1" max={year} required defaultValue={mode === 'incremental' ? new Date(Date.now() - 120 * 86400000).getFullYear() : settings.data?.start_year ?? 2022} /></label>
            <label>To year<input name="end" type="number" min="1" max={year} required defaultValue={year} /></label>
          </div>
          <fieldset><legend>Categories</legend><div className="checkbox-list">{categories.map(category => <label key={category}>
            <input type="checkbox" name="categories" value={category} defaultChecked onChange={event =>
              event.currentTarget.form?.querySelector<HTMLInputElement>('input[name=categories]')?.setCustomValidity('')
            } />{category}</label>)}</div></fieldset>
          <p className="sync-help">Start new sync creates a separate job. In Historical mode, it scans the selected years again. To continue an unfinished job, use Resume from checkpoint.</p>
          <Failure error={start.error} />
          <button className="button primary" disabled={!state.data?.key_configured || active || start.isPending}><ArrowDownUp size={18} /> Start new sync</button>
        </form>
      </section>
      <section className="panel detail-section">
        <h2>OpenAlex daily free API quota</h2>
        <p className="quota-value">{state.data?.remaining == null ? 'Awaiting quota check' : '$' + state.data.remaining.toFixed(4) + ' remaining'}</p>
        <p className="muted">OpenAlex displays the remaining free API allowance in dollars. The app pauses sync when that allowance runs out, with no charge.</p>
        <p className="muted">{state.data?.resets_at ? 'Resets ' + displayTime(state.data.resets_at) : 'Resets daily at midnight UTC.'}</p>
        <h2 className="section-gap">{running ? 'Current synchronization' : latest && canResume(latest) ? 'Unfinished synchronization' : 'Latest synchronization'}</h2>
        <Failure error={control.error} />
        {latest ? <Checkpoint job={latest} act={act} pending={control.isPending} /> : <p className="muted">There are no synchronization jobs yet.</p>}
      </section>
      <section className="panel detail-section wide">
        <h2>Synchronization history</h2>
        {state.data?.jobs.length ? <div className="job-history">
          {state.data.jobs.map(job => <details key={job.id}><summary>
            <span>{modes[job.mode]} <small>{displayTime(job.created_at)}</small></span>
            <span className={'pill ' + (job.status === 'completed' ? 'open' : 'neutral')}>{statusLabels[job.status] ?? job.status}</span>
          </summary><Checkpoint job={job} act={act} pending={control.isPending || (active && job.status !== 'running')} /></details>)}
        </div> : <p className="muted">Completed and interrupted jobs will appear here.</p>}
      </section>
    </div>
  </>
}
