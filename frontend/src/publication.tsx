import { type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ArrowUpRight, Bookmark, Check, Download, Landmark, Link2 } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, categories, displayDate, displayNumber, doiLink, json, libraryDefault, readingStates, sources, type Detail, type Settings, type Tracking } from './api'
import { External, Failure, Impact, Loading, Notice } from './ui'

function TrackingForm({ item, save, pending }: { item: Detail; save: (patch: Partial<Tracking>) => void; pending: boolean }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const source = data.get('source') as Tracking['download_source']
    const formPatch: Partial<Tracking> = {
      reading: data.get('reading') as Tracking['reading'],
      category_override: (data.get('category') || null) as Tracking['category_override'],
    }
    if (source !== item.download_source) {
      formPatch.download_source = source
      formPatch.downloaded = source !== 'Not Downloaded'
    }
    for (const key of ['first_download', 'latest_download', 'started_reading', 'completed_reading'] as const) {
      const value = String(data.get(key) || '')
      if (value && value !== item[key]) formPatch[key] = value
    }
    save(formPatch)
  }
  return <form className="form" onSubmit={submit}>
    <label>Download source<select name="source" defaultValue={item.download_source}>{sources.map(source => <option key={source}>{source}</option>)}</select></label>
    <label>Reading status<select name="reading" defaultValue={item.reading}>{readingStates.map(state => <option key={state}>{state}</option>)}</select></label>
    <div className="form-grid dates">
      {([['first_download', 'First download'], ['latest_download', 'Latest download'], ['started_reading', 'Started reading'], ['completed_reading', 'Completed reading']] as const)
        .map(([key, label]) => <label key={key}>{label}<input type="date" name={key} defaultValue={item[key] || ''} /></label>)}
    </div>
    <label>Primary category<select name="category" defaultValue={item.category_override ?? ''}>
      <option value="">Use catalog category ({item.source_category})</option>{categories.map(category => <option key={category}>{category}</option>)}
    </select></label>
    <button className="button primary" disabled={pending}>Save tracking</button>
  </form>
}

export default function PublicationPage() {
  const { id } = useParams()
  const cache = useQueryClient()
  const itemQuery = useQuery({ queryKey: ['publication', id], queryFn: () => api<Detail>('/publications/' + id) })
  const settings = useQuery({ queryKey: ['settings'], queryFn: () => api<Settings>('/settings') })
  const tracking = useMutation({
    mutationFn: (patch: Partial<Tracking>) => api<Detail>('/publications/' + id + '/tracking', json('PATCH', patch)),
    onSuccess: data => {
      cache.setQueryData(['publication', id], data)
      for (const key of ['overview', 'results']) cache.invalidateQueries({ queryKey: [key] })
    },
  })
  if (itemQuery.isPending) return <Loading />
  if (!itemQuery.data) return <><Link to="/search" className="back-link"><ArrowLeft size={16} /> Publication search</Link><Failure error={itemQuery.error} /></>
  const item = itemQuery.data
  const stats = [
    ['Total citations', displayNumber(item.citations)],
    ['Citations per year', displayNumber(item.citations_per_year, 2)],
    ['FWCI', displayNumber(item.fwci, 2)],
    ['Normalized percentile', item.percentile == null ? 'N/A' : displayNumber(item.percentile * 100, 2) + '%'],
    ['References', displayNumber(item.references)],
  ]
  const metadata = [
    ['Publication date', item.publication_date ? displayDate(item.publication_date) : item.publication_year],
    ['Journal', item.journal], ['Publisher', item.publisher], ['ISBN', item.isbn?.join(', ')],
    ['Edition', item.edition], ['ISSN', item.issn?.join(', ')], ['Language', item.language],
    ['License', item.license], ['OpenAlex ID', item.openalex_id], ['Metadata source', item.source_provider],
    ['First collected', displayDate(item.first_collected)], ['Metadata updated', displayDate(item.last_updated)],
  ]
  return <>
    <Link to="/search" className="back-link"><ArrowLeft size={16} /> Publication search</Link>
    <header className="publication-heading">
      <div className="tag-list"><span className="pill neutral">{item.type}</span><span className="pill accent">{item.category}</span>
        <span className={'pill ' + (item.is_oa ? 'open' : 'neutral')}>{item.is_oa == null ? 'Access unknown' : item.is_oa ? 'Open access' : 'Closed access'}</span></div>
      <h1>{item.title}</h1>
      <p>{item.authors?.join(', ') || 'Authors unavailable'}</p>
      <div className="actions">
        {item.official_url && <External href={item.official_url}>Publisher page <ArrowUpRight size={16} /></External>}
        {item.doi && <External href={doiLink(item.doi)}><Link2 size={16} /> DOI link</External>}
        {item.oa_pdf_url && <External href={item.oa_pdf_url}><Download size={16} /> Open access PDF</External>}
        <External href={settings.data?.library_url || libraryDefault}><Landmark size={16} /> University library</External>
      </div>
    </header>
    <div className="detail-grid">
      <div className="detail-body">
        <section className="panel detail-section"><h2>Abstract</h2><p className={item.abstract ? 'abstract' : 'muted'}>{item.abstract || 'Abstract unavailable from the metadata source.'}</p>
          {item.topics && <div className="tag-list detail-tags">{item.topics.map(topic => <span className="pill neutral" key={topic}>{topic}</span>)}</div>}
        </section>
        <section className="panel detail-section">
          <h2>Citation metrics</h2>
          <div className="citation-grid">{stats.map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}
            <div><span>Citation impact</span><Impact label={item.impact} /></div>
          </div>
          <p className="muted">Citations per year is the lifetime average, using a minimum publication age of one year. OpenAlex normalized metrics describe citation performance within the source’s reference cohort.{item.cohort && ' Subfield ID ' + item.cohort + '.'}</p>
        </section>
        <section className="panel detail-section"><h2>Publication information</h2>
          <dl className="metadata-list">
            {item.doi && <div><dt>DOI</dt><dd><External className="text-link" href={doiLink(item.doi)}>{item.doi}</External></dd></div>}
            {metadata.filter(([, value]) => value != null && value !== '').map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
          </dl>
          {item.versions.length > 0 && <><h3>Known versions</h3><ul className="version-list">{item.versions.map((version, index) =>
            <li key={index}>{version.id ? <Link className="text-link" to={'/publications/' + version.id}>{version.relation}</Link>
              : <External className="text-link" href={version.doi ? doiLink(version.doi) : 'https://openalex.org/' + version.openalex_id}>{version.relation} <ArrowUpRight size={14} /></External>}</li>
          )}</ul></>}
        </section>
      </div>
      <section className="panel detail-section tracking-panel">
        <h2>Personal tracking</h2>
        <div className="tag-list"><span className={'pill ' + (item.downloaded ? 'open' : 'neutral')}>{item.downloaded ? 'Downloaded' : 'Not Downloaded'}</span><span className="pill neutral">{item.reading}</span></div>
        <div className="actions track-actions">
          <button className="button" disabled={tracking.isPending} onClick={() => tracking.mutate({ downloaded: true })}><Download size={16} /> {item.downloaded ? 'Record download again' : 'Mark as Downloaded'}</button>
          <button className="button" disabled={tracking.isPending || item.reading === 'Read'} onClick={() => tracking.mutate({ reading: 'Read' })}><Check size={16} /> Mark as Read</button>
          <button className={'icon-button ' + (item.bookmarked ? 'active' : '')} disabled={tracking.isPending} title={item.bookmarked ? 'Remove bookmark' : 'Bookmark publication'} aria-label={item.bookmarked ? 'Remove bookmark' : 'Bookmark publication'}
            onClick={() => tracking.mutate({ bookmarked: !item.bookmarked })}><Bookmark size={16} fill={item.bookmarked ? 'currentColor' : 'none'} /></button>
        </div>
        <Failure error={tracking.error} />{tracking.isSuccess && <Notice>Tracking saved.</Notice>}
        <TrackingForm key={[item.id, item.download_source, item.reading, item.category_override, item.first_download, item.latest_download, item.started_reading, item.completed_reading].join('|')}
          item={item} save={patch => tracking.mutate(patch)} pending={tracking.isPending} />
      </section>
    </div>
  </>
}
