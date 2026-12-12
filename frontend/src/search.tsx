import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { createColumnHelper, flexRender, getCoreRowModel, useReactTable, type VisibilityState } from '@tanstack/react-table'
import { ArrowDown, ArrowDownToLine, ArrowUp, Bookmark, Check, ChevronLeft, ChevronRight, Columns3, ExternalLink, Filter, Plus, Search, Upload, X } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, categories, displayNumber, json, readingStates, sources, type Publication, type Results, type Tracking } from './api'
import { Dialog, Failure, Impact, Loading, Notice, PageTitle } from './ui'

type Scope = 'all' | 'library' | 'bookmarks'
type DialogName = 'filters' | 'import' | 'csv' | 'bulk' | null

const titles = { all: 'Publication search', library: 'My Library', bookmarks: 'Bookmarks' }
const descriptions = {
  all: 'Search titles, abstracts, authors, journals, DOI and topics in your local catalog.',
  library: 'Publications with download, reading or bookmark activity.',
  bookmarks: 'Publications saved for later.',
}
const optional = {
  authors: 'Authors', category: 'Category', type: 'Type', publication_year: 'Year', venue: 'Journal / Publisher',
  citations: 'Citations', velocity: 'Citations / year', fwci: 'FWCI', percentile: 'Percentile', impact: 'Impact',
  access: 'Access', downloaded: 'Downloaded', reading: 'Reading',
}
const defaultColumns: VisibilityState = { authors: false, velocity: false, fwci: false, percentile: false }
const sortOptions = {
  date: 'Publication date', year: 'Publication year', citations: 'Total citations', velocity: 'Citations per year',
  percentile: 'Normalized citation percentile', fwci: 'FWCI', title: 'Title',
}
const filterFields: { key: string; text: string; type?: string; options?: (string | [string, string])[] }[] = [
  { key: 'category', text: 'Primary category', options: [...categories] },
  { key: 'type', text: 'Publication type', options: ['Paper', 'Book'] },
  { key: 'from_year', text: 'From year', type: 'number' }, { key: 'to_year', text: 'To year', type: 'number' },
  { key: 'journal', text: 'Journal' }, { key: 'publisher', text: 'Publisher' },
  { key: 'min_citations', text: 'Minimum citations', type: 'number' }, { key: 'max_citations', text: 'Maximum citations', type: 'number' },
  { key: 'impact', text: 'Citation impact', options: ['Exceptional', 'Very High', 'High', 'Moderate', 'Low', 'N/A'] },
  { key: 'access', text: 'Open access', options: [['true', 'Open access'], ['false', 'Closed'], ['unknown', 'Unknown']] },
  { key: 'reading', text: 'Reading status', options: [...readingStates] },
  { key: 'downloaded', text: 'Download status', options: [['true', 'Downloaded'], ['false', 'Not Downloaded']] },
  { key: 'download_source', text: 'Download source', options: [...sources] },
  { key: 'bookmarked', text: 'Bookmark', options: [['true', 'Bookmarked'], ['false', 'Not Bookmarked']] },
]

const column = createColumnHelper<Publication>()

function selectType(name = 'type') {
  return <select name={name} defaultValue="Paper"><option>Paper</option><option>Book</option></select>
}

function categoryInput(required: boolean, label = 'Primary category', name = 'category') {
  return <label>{label}<select name={name} required={required} defaultValue="">
    <option value="">{required ? 'Select category' : 'Use provider classification'}</option>
    {categories.map(category => <option key={category}>{category}</option>)}
  </select></label>
}

function PublicationImport({ close }: { close: () => void }) {
  const navigate = useNavigate()
  const cache = useQueryClient()
  const [method, setMethod] = useState('doi')
  const descriptions: Record<string, string> = {
    doi: 'DOI', openalex: 'OpenAlex ID', isbn: 'ISBN', url: 'Publication URL', manual: 'Title',
  }
  const change = useMutation({
    mutationFn: (body: unknown) => api<{ id: string }>('/import', json('POST', body)),
    onSuccess: ({ id }) => {
      cache.invalidateQueries()
      close()
      navigate('/publications/' + id)
    },
  })
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const fields = (key: string) => String(form.get(key) || '').trim()
    const authors = fields('authors').split(';').map(author => author.trim()).filter(Boolean)
    change.mutate({
      method, value: fields('value'), title: fields('title') || null, category: fields('category') || null,
      type: method === 'isbn' ? 'Book' : fields('type') || null,
      year: fields('year') ? Number(fields('year')) : null, authors: authors.length ? authors : null,
      edition: fields('edition') || null,
    })
  }
  return <Dialog title="Add publication" close={close}>
    <form onSubmit={submit} className="form">
      <label>Import by<select value={method} onChange={event => { setMethod(event.target.value); change.reset() }}>
        {Object.entries(descriptions).map(([value, name]) => <option value={value} key={value}>{name}</option>)}
      </select></label>
      <label>{descriptions[method]}<input name="value" key={method} required maxLength={2000} /></label>
      {method !== 'openalex' && method !== 'manual' &&
        <label>Title for manual entry <span className="muted">(if metadata is unavailable)</span><input name="title" maxLength={2000} /></label>}
      {categoryInput(method === 'manual')}
      {method !== 'openalex' && <div className="form-grid">
        {method !== 'isbn' && <label>Publication type{selectType()}</label>}
        <label>Publication year<input name="year" type="number" min="1" /></label>
        <label>Authors <span className="muted">(semicolon-separated)</span><input name="authors" /></label>
        <label>Edition <span className="muted">(books)</span><input name="edition" /></label>
      </div>}
      <Failure error={change.error} />
      <footer><button type="button" className="button" onClick={close}>Cancel</button><button className="button primary" disabled={change.isPending}>
        {change.isPending ? 'Looking up publication…' : 'Add publication'}
      </button></footer>
    </form>
  </Dialog>
}

function CsvImport({ close }: { close: () => void }) {
  const cache = useQueryClient()
  const change = useMutation({
    mutationFn: (form: FormData) => api<{ accepted: number; errors: { row: number; message: string }[] }>(
      '/import/csv?' + new URLSearchParams({ category: String(form.get('category')), type: String(form.get('type')) }),
      { method: 'POST', body: form },
    ),
    onSuccess: () => cache.invalidateQueries(),
  })
  return <Dialog title="Import CSV" close={close}>
    <form className="form" onSubmit={event => { event.preventDefault(); change.mutate(new FormData(event.currentTarget)) }}>
      <p className="muted">Use DOI or title, with optional publication year, download status, and reading status. Existing reading history is preserved.</p>
      <label>CSV file<input type="file" name="file" accept=".csv,text/csv" required /></label>
      <div className="form-grid">{categoryInput(true, 'Default category for new rows')}<label>Default type{selectType()}</label></div>
      <Failure error={change.error} />
      {change.data && <Notice><div>{displayNumber(change.data.accepted)} rows imported.
        {change.data.errors.length > 0 && <ul className="import-errors">{change.data.errors.map(error => <li key={error.row}>Row {error.row} · {error.message}</li>)}</ul>}
      </div></Notice>}
      <footer><button type="button" className="button" onClick={close}>Close</button><button className="button primary" disabled={change.isPending}>{change.isPending ? 'Importing…' : 'Import CSV'}</button></footer>
    </form>
  </Dialog>
}

function Filters({ current, apply, clear }: { current: URLSearchParams; apply: (values: Record<string, string>) => void; clear: () => void }) {
  return <form className="form filter-form" onSubmit={event => {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    apply(Object.fromEntries(filterFields.map(({ key }) => [key, String(data.get(key) || '').trim()])))
  }}>
    <div className="filter-grid">
      {filterFields.map(({ key, text, type, options }) => <label key={key}>{text}
        {options ? <select name={key} defaultValue={current.get(key) || ''}><option value="">Any</option>
          {options.map(option => {
            const [id, name] = typeof option === 'string' ? [option, option] : option
            return <option value={id} key={id}>{name}</option>
          })}
        </select> : <input name={key} type={type || 'text'} min={key.includes('year') ? 1 : 0} defaultValue={current.get(key) || ''} />}
      </label>)}
    </div>
    <footer><button type="button" className="button" onClick={clear}>Clear filters</button><button className="button primary">Apply filters</button></footer>
  </form>
}

function BulkEditor({ count, save, pending, error, close }: {
  count: number; save: (patch: Partial<Tracking>) => void; pending: boolean; error: unknown; close: () => void
}) {
  const [status, setStatus] = useState('')
  return <Dialog title={'Update ' + count + ' selected publications'} close={close}>
    <form className="form" onSubmit={event => {
      event.preventDefault()
      const form = new FormData(event.currentTarget)
      const patch: Partial<Tracking> = {}
      if (form.get('reading')) patch.reading = form.get('reading') as Tracking['reading']
      if (status) patch.downloaded = status === 'yes'
      if (status === 'yes' && form.get('source')) patch.download_source = form.get('source') as Tracking['download_source']
      if (form.get('bookmark')) patch.bookmarked = form.get('bookmark') === 'yes'
      if (Object.keys(patch).length) save(patch)
    }}>
      <label>Reading status<select name="reading"><option value="">Keep current</option>{readingStates.map(state => <option key={state}>{state}</option>)}</select></label>
      <label>Download status<select value={status} onChange={event => setStatus(event.target.value)}><option value="">Keep current</option><option value="yes">Downloaded</option><option value="no">Not Downloaded</option></select></label>
      {status === 'yes' && <label>Download source<select name="source"><option value="">Keep current if set</option>{sources.slice(1).map(source => <option key={source}>{source}</option>)}</select></label>}
      <label>Bookmark<select name="bookmark"><option value="">Keep current</option><option value="yes">Bookmarked</option><option value="no">Not Bookmarked</option></select></label>
      <Failure error={error} />
      <footer><button type="button" onClick={close} className="button">Cancel</button><button className="button primary" disabled={pending}>Save tracking</button></footer>
    </form>
  </Dialog>
}

export default function SearchPage({ scope }: { scope: Scope }) {
  const cache = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [text, setText] = useState(params.get('q') || '')
  const [show, setShow] = useState<DialogName>(() => params.get('add') ? 'import' : null)
  const [selection, setSelection] = useState<Record<string, boolean>>({})
  const [status, setStatus] = useState('')
  const filterButton = useRef<HTMLButtonElement>(null)
  const [visibility, setVisibility] = useState<VisibilityState>(() => {
    try { return { ...defaultColumns, ...JSON.parse(localStorage.getItem('research-columns') || '{}') } }
    catch { return defaultColumns }
  })
  const queryParams = new URLSearchParams(params)
  queryParams.delete('add')
  if (scope !== 'all') queryParams.set('scope', scope)
  const queryKey = queryParams.toString()
  const selected = Object.keys(selection).filter(key => selection[key])
  const filterCount = filterFields.filter(({ key }) => params.has(key)).length
  const { data, error, isPending, isFetching } = useQuery({
    queryKey: ['results', queryKey],
    queryFn: ({ signal }) => api<Results>('/publications?' + queryKey, { signal }),
    placeholderData: keepPreviousData,
  })
  const tracking = useMutation({
    mutationFn: ({ ids, patch }: { ids: string[]; patch: Partial<Tracking> }) =>
      api<{ updated: number }>('/tracking', json('PATCH', { ids, tracking: patch })),
    onSuccess: result => {
      cache.invalidateQueries()
      setStatus(result.updated === 1 ? 'Tracking updated.' : result.updated + ' publications updated.')
      setSelection({})
      setShow(null)
    },
  })
  useEffect(() => { setText(params.get('q') || '') }, [params])
  useEffect(() => {
    if (text.trim() === (params.get('q') || '')) return
    const timer = window.setTimeout(() => {
      setParams(previous => {
        const next = new URLSearchParams(previous)
        if (text.trim()) next.set('q', text.trim())
        else next.delete('q')
        next.delete('page')
        return next
      })
    }, 350)
    return () => window.clearTimeout(timer)
  }, [text, params, setParams])
  useEffect(() => { setSelection({}) }, [queryKey])
  useEffect(() => { localStorage.setItem('research-columns', JSON.stringify(visibility)) }, [visibility])

  function update(values: Record<string, string>, keepPage = false) {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    if (!keepPage) next.delete('page')
    setParams(next)
  }
  function clear() {
    update(Object.fromEntries(filterFields.map(({ key }) => [key, ''])))
    setShow(null)
  }
  function endDialog() {
    if (show === 'filters') filterButton.current?.focus()
    if (params.has('add')) update({ add: '' }, true)
    setShow(null)
  }
  function toggleBookmark(item: Publication) {
    tracking.mutate({ ids: [item.id], patch: { bookmarked: !item.bookmarked } })
  }
  const columns = [
    column.display({ id: 'select', header: ({ table }) => <input type="checkbox" aria-label="Select all on this page" checked={table.getIsAllPageRowsSelected()} onChange={table.getToggleAllPageRowsSelectedHandler()} />, cell: ({ row }) =>
      <input type="checkbox" aria-label={'Select ' + row.original.title} checked={row.getIsSelected()} onChange={row.getToggleSelectedHandler()} /> }),
    column.accessor('title', { header: 'Title', cell: ({ row }) => <Link className="publication-title" to={'/publications/' + row.original.id}>{row.original.title}</Link> }),
    column.accessor('authors', { header: 'Authors', cell: ({ getValue }) => getValue()?.join(', ') || '—' }),
    column.accessor('category', { header: 'Category', cell: ({ getValue }) => <span className="table-category">{getValue()}</span> }),
    column.accessor('type', { header: 'Type', cell: ({ getValue }) => <span className="pill neutral">{getValue()}</span> }),
    column.accessor('publication_year', { header: 'Year', cell: ({ getValue }) => getValue() ?? '—' }),
    column.display({ id: 'venue', header: 'Journal / Publisher', cell: ({ row }) => <span className="venue">{row.original.journal || row.original.publisher || '—'}</span> }),
    column.accessor('citations', { header: 'Citations', cell: ({ getValue }) => displayNumber(getValue()) }),
    column.accessor('citations_per_year', { id: 'velocity', header: 'Citations / year', cell: ({ getValue }) => displayNumber(getValue(), 2) }),
    column.accessor('fwci', { header: 'FWCI', cell: ({ getValue }) => displayNumber(getValue(), 2) }),
    column.accessor('percentile', { header: 'Percentile', cell: ({ getValue }) => getValue() == null ? 'N/A' : displayNumber(getValue()! * 100, 2) + '%' }),
    column.accessor('impact', { header: 'Impact', cell: ({ getValue }) => <Impact label={getValue()} /> }),
    column.display({ id: 'access', header: 'Access', cell: ({ row }) => <span className={'pill ' + (row.original.is_oa ? 'open' : 'neutral')}>{row.original.is_oa == null ? 'Unknown' : row.original.is_oa ? 'Open' : 'Closed'}</span> }),
    column.accessor('downloaded', { header: 'Download', cell: ({ row }) => <span className={row.original.downloaded ? 'downloaded' : 'muted'} title={row.original.download_source}>
      {row.original.downloaded ? <><Check size={14} /> Downloaded</> : 'Not downloaded'}</span> }),
    column.accessor('reading', { header: 'Reading', cell: ({ getValue }) => <span className={'pill ' + (getValue() === 'Unread' ? 'neutral' : 'open')}>{getValue()}</span> }),
    column.display({ id: 'actions', header: 'Actions', cell: ({ row }) => <div className="row-actions">
      <button className={'icon-button ' + (row.original.bookmarked ? 'active' : '')} title={row.original.bookmarked ? 'Remove bookmark' : 'Bookmark publication'}
        aria-label={row.original.bookmarked ? 'Remove bookmark' : 'Bookmark publication'} disabled={tracking.isPending} onClick={() => toggleBookmark(row.original)}>
        <Bookmark size={16} fill={row.original.bookmarked ? 'currentColor' : 'none'} />
      </button>
      <Link className="icon-button" to={'/publications/' + row.original.id} target="_blank" rel="noopener noreferrer" title="Open publication in a new tab" aria-label="Open publication in a new tab"><ExternalLink size={16} /></Link>
    </div> }),
  ]
  const table = useReactTable({
    data: data?.items ?? [], columns, state: { rowSelection: selection, columnVisibility: visibility },
    onRowSelectionChange: setSelection, onColumnVisibilityChange: setVisibility,
    manualPagination: true, manualSorting: true, getRowId: row => row.id, getCoreRowModel: getCoreRowModel(),
  })
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1
  const size = params.get('size') ?? '25'
  const currentPage = data?.page ?? 1
  let empty: ReactNode = null
  if (!isPending && !isFetching && data?.total === 0) {
    empty = <div className="empty table-empty"><span className="empty-icon"><Search size={20} /></span>
      <h2>{filterCount || text ? 'No matching publications' : scope === 'all' ? 'No publications in the catalog' : scope === 'library' ? 'No tracked publications' : 'No bookmarked publications'}</h2>
      <p>{filterCount || text ? 'Adjust the search or filters to broaden your results.' : 'Browse the catalog or import a publication to start tracking.'}</p>
      {filterCount || text ? <button className="button" onClick={() => { setText(''); update({ q: '', ...Object.fromEntries(filterFields.map(({ key }) => [key, ''])) }) }}>Reset search</button>
        : scope === 'all' ? <Link className="button" to="/sync">Go to Metadata Sync</Link> : <Link className="button" to="/search">Search publications</Link>}
    </div>
  }
  return <>
    <PageTitle title={titles[scope]} description={descriptions[scope]} actions={<>
      <button className="button" onClick={() => setShow('csv')}><Upload size={16} /> Import CSV</button>
      <button className="button primary" onClick={() => setShow('import')}><Plus size={18} /> Add publication</button>
    </>} />
    <div className="search-panel panel">
      <div className="search-control">
        <form className="search-box" role="search" onSubmit={event => { event.preventDefault(); update({ q: text.trim() }) }}>
          <Search size={20} /><input aria-label="Search publications" placeholder="Title, author, keyword or DOI" value={text} maxLength={500} onChange={event => setText(event.target.value)} />
          {text && <button className="icon-button" type="button" title="Clear search" aria-label="Clear search" onClick={() => { setText(''); update({ q: '' }) }}><X size={16} /></button>}
        </form>
        <button ref={filterButton} className={'button ' + (filterCount ? 'filter-active' : '')} onClick={() => setShow('filters')}><Filter size={16} /> Filters{filterCount > 0 && <span className="filter-count">{filterCount}</span>}</button>
      </div>
      <div className="search-options">
        <div className="result-count" role="status">{data ? <><strong>{displayNumber(data.total)}</strong> {data.total === 1 ? 'publication' : 'publications'}</> : 'Publications'}{isFetching && !isPending && <span className="muted"> · Updating</span>}</div>
        <div className="table-tools">
          {filterCount > 0 && <button className="button plain" onClick={clear}>Clear filters</button>}
          <label className="inline-label">Sort by<select aria-label="Sort publications" value={params.get('sort') || 'date'} onChange={event => update({ sort: event.target.value })}>
            {Object.entries(sortOptions).map(([id, name]) => <option value={id} key={id}>{name}</option>)}
          </select></label>
          <button className="icon-button" title={params.get('direction') === 'asc' ? 'Sort descending' : 'Sort ascending'} aria-label={params.get('direction') === 'asc' ? 'Sort descending' : 'Sort ascending'} onClick={() => update({ direction: params.get('direction') === 'asc' ? 'desc' : 'asc' })}>
            {params.get('direction') === 'asc' ? <ArrowUp size={16} /> : <ArrowDown size={16} />}
          </button>
          <details className="columns-menu"><summary className="button"><Columns3 size={16} /> Columns</summary>
            <div className="menu-panel">{Object.entries(optional).map(([id, label]) => <label key={id}>
              <input type="checkbox" checked={table.getColumn(id)?.getIsVisible() ?? true} onChange={table.getColumn(id)?.getToggleVisibilityHandler()} /> {label}
            </label>)}</div>
          </details>
          <a className="button" href={'/api/export/csv?' + queryKey}><ArrowDownToLine size={16} /> Export CSV</a>
        </div>
      </div>
      {filterCount > 0 && <div className="filter-chips">{filterFields.filter(({ key }) => params.has(key)).map(({ key, text, options }) => {
        const value = params.get(key)
        const option = options?.find(item => Array.isArray(item) && item[0] === value)
        return <button key={key} className="chip" onClick={() => update({ [key]: '' })} title={'Remove ' + text}>{text} · {Array.isArray(option) ? option[1] : value}<X size={13} /></button>
      })}</div>}
    </div>
    {status && <Notice>{status}</Notice>}
    <Failure error={error || (show !== 'bulk' && tracking.error)} />
    {isPending && <Loading />}
    {selected.length > 0 && <div className="selection-bar">
      <span>{selected.length} selected on this page</span>
      <button className="button" onClick={() => { tracking.reset(); setShow('bulk') }}>Update tracking</button>
      <button className="button plain" onClick={() => setSelection({})}>Clear selection</button>
    </div>}
    <section className="panel table-panel" aria-label="Publication results">
      <div className="table-scroll" tabIndex={0} aria-label="Scrollable publication table">
        <table>
          <thead>{table.getHeaderGroups().map(group => <tr key={group.id}>{group.headers.map(header =>
            <th key={header.id} scope="col" data-column={header.column.id}>{flexRender(header.column.columnDef.header, header.getContext())}</th>)}</tr>)}</thead>
          <tbody>{table.getRowModel().rows.map(row => <tr className={row.getIsSelected() ? 'row-selected' : ''} key={row.id}>
            {row.getVisibleCells().map(cell => <td key={cell.id} data-column={cell.column.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
      {empty}
      <div className="pagination">
        <label>Rows per page<select value={size} onChange={event => update({ size: event.target.value })}>{[25, 50, 100, 200].map(count => <option key={count}>{count}</option>)}</select></label>
        <div><span>Page {displayNumber(currentPage)} of {displayNumber(pages)}</span>
          <button className="icon-button" title="Previous page" aria-label="Previous page" disabled={currentPage <= 1 || isFetching} onClick={() => update({ page: String(currentPage - 1) }, true)}><ChevronLeft size={18} /></button>
          <button className="icon-button" title="Next page" aria-label="Next page" disabled={currentPage >= pages || isFetching} onClick={() => update({ page: String(currentPage + 1) }, true)}><ChevronRight size={18} /></button>
        </div>
      </div>
    </section>
    {show === 'filters' && <Dialog title="Filter publications" close={endDialog}><Filters current={params} apply={values => { update(values); setShow(null) }} clear={clear} /></Dialog>}
    {show === 'import' && <PublicationImport close={endDialog} />}
    {show === 'csv' && <CsvImport close={endDialog} />}
    {show === 'bulk' && <BulkEditor count={selected.length} pending={tracking.isPending} error={tracking.error} close={endDialog}
      save={patch => tracking.mutate({ ids: selected, patch })} />}
  </>
}
