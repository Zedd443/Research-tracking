import { useQuery } from '@tanstack/react-query'
import { ArrowDownUp, ArrowRight, BookOpen, Bookmark, CheckCheck, Database, Download, FileText, Layers, Search } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, categories, displayDate, displayNumber, displayTime, type Category } from './api'
import { Failure, Loading, PageTitle } from './ui'

interface OverviewData {
  total: number
  papers: number
  books: number
  downloaded: number
  read: number
  unread: number
  bookmarked: number
  years: { year: number | null; count: number }[]
  categories: { category: Category; count: number }[]
  recent: { id: string; title: string; reading: string; started_reading: string | null; completed_reading: string | null }[]
  last_sync: string | null
}

export default function Overview() {
  const { data, error, isPending } = useQuery({ queryKey: ['overview'], queryFn: () => api<OverviewData>('/overview') })
  const metrics = [
    { label: 'Publications', key: 'total', Icon: Database, url: '/search' },
    { label: 'Papers', key: 'papers', Icon: FileText, url: '/search?type=Paper' },
    { label: 'Books', key: 'books', Icon: BookOpen, url: '/search?type=Book' },
    { label: 'Downloaded', key: 'downloaded', Icon: Download, url: '/library?downloaded=true' },
    { label: 'Read', key: 'read', Icon: CheckCheck, url: '/library?reading=Read' },
    { label: 'Unread', key: 'unread', Icon: Layers, url: '/search?reading=Unread' },
    { label: 'Bookmarks', key: 'bookmarked', Icon: Bookmark, url: '/bookmarks' },
  ] as const
  return <>
    <PageTitle title="Overview" description="Publication coverage and your reading activity." actions={
      <Link to="/search" className="button primary"><Search size={18} /> Search publications</Link>
    } />
    <Failure error={error} />{isPending && <Loading />}
    {data && <>
      {data.total === 0 && <div className="empty-banner">
        <span className="empty-icon"><Database size={20} /></span>
        <div><strong>Your catalog is empty</strong><p>Sync OpenAlex metadata or add your first publication.</p></div>
        <Link className="button" to="/sync">Configure sync <ArrowRight size={16} /></Link>
        <Link className="button plain" to="/search?add=1">Add publication</Link>
      </div>}
      <div className="metrics">
        {metrics.map(({ label, key, Icon, url }) => <Link className="metric" to={url} key={key}>
          <span><Icon size={16} />{label}</span><strong>{displayNumber(data[key])}</strong>
        </Link>)}
      </div>
      <div className="dashboard-grid">
        <section className="panel dashboard-section">
          <h2>Publications by category</h2>
          <ul className="category-counts">
            {categories.map((category, index) => {
              const count = data.categories.find(row => row.category === category)?.count ?? 0
              return <li key={category}><Link to={'/search?category=' + encodeURIComponent(category)}>
                <span className={'category-dot category-' + index} /><span>{category}</span><strong>{displayNumber(count)}</strong>
              </Link><div className="rail"><span className={'category-' + index} style={{ width: (data.total ? count / data.total * 100 : 0) + '%' }} /></div></li>
            })}
          </ul>
        </section>
        <section className="panel dashboard-section">
          <h2>Publications by year</h2>
          {data.years.length ? <ul className="year-counts">{data.years.map(({ year, count }) =>
            <li key={year ?? 'unknown'}>{year ? <Link to={'/search?from_year=' + year + '&to_year=' + year}>{year}</Link> : <span>Year unavailable</span>}<span>{displayNumber(count)}</span></li>
          )}</ul> : <p className="muted">No publication years to display.</p>}
        </section>
        <section className="panel dashboard-section">
          <h2>Recent reading activity</h2>
          {data.recent.length ? <ul className="year-counts">{data.recent.map(item => <li key={item.id}>
            <Link to={'/publications/' + item.id}>{item.title}</Link>
            <span>{item.reading} · {displayDate(item.completed_reading || item.started_reading)}</span>
          </li>)}</ul> : <p className="muted">Reading activity will appear here after you start or finish a publication.</p>}
        </section>
        <section className="panel dashboard-section">
          <h2>Metadata synchronization</h2>
          <p className="muted">Last successful sync</p><p className="sync-timestamp">{data.last_sync ? displayTime(data.last_sync) : 'No completed sync'}</p>
          <Link className="button" to="/sync"><ArrowDownUp size={16} /> View synchronization</Link>
        </section>
      </div>
    </>}
  </>
}
