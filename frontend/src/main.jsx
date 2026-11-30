import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowDownToLine, ArrowRight, BookOpen, Database, FileSearch, Search,
} from 'lucide-react'
import './style.css'

const sources = [
  ['ieee', 'IEEE Xplore'],
  ['acm', 'ACM Digital Library'],
  ['scopus', 'Scopus'],
  ['sciencedirect', 'ScienceDirect'],
  ['arxiv', 'arXiv'],
  ['springer', 'Springer Nature'],
]
const sourceNames = Object.fromEntries(sources)
const examples = ['"code generation" AND interpretability', 'explainability OR attribution', '"program repair" NOT testing']

async function request(path, body, signal) {
  const response = await fetch('/api/' + path, {
    signal,
    ...(body && {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string' ? error.detail : 'The API is unavailable. Try again.')
  }
  return response.json()
}

function exportCsv(publications) {
  const header = ['rank', 'title', 'authors', 'year', 'venue', 'doi', 'sources']
  const rows = publications.map(({ rank, title, authors, year, venue, doi, sources: recordSources }) => (
    [rank, title, authors.join('; '), year, venue, doi ?? '', recordSources.map(id => sourceNames[id]).join('; ')]
  ))
  const csv = [header, ...rows].map(row => row.map(value => {
    const cell = String(value)
    const safe = /^[\s]*[=+@-]|^[\t\r\n]/.test(cell) ? "'" + cell : cell
    return '"' + safe.replaceAll('"', '""') + '"'
  }).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const link = Object.assign(document.createElement('a'), { href: url, download: 'athena-literature.csv' })
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function App() {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(sources.map(([id]) => id))
  const [yearFrom, setYearFrom] = useState('')
  const [yearTo, setYearTo] = useState('')
  const [publications, setPublications] = useState([])
  const [mode, setMode] = useState('connecting')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [missingOnly, setMissingOnly] = useState(false)
  const [view, setView] = useState('search')

  useEffect(() => {
    const controller = new AbortController()
    request('workspace', null, controller.signal).then(data => {
      setMode(data.corpus)
      setPublications(data.publications)
    }).catch(error => {
      if (error.name !== 'AbortError') setMode('offline')
    })
    return () => controller.abort()
  }, [])

  async function search(event) {
    event.preventDefault()
    setError('')
    if (!selected.length) {
      setError('Select at least one database.')
      return
    }
    if (yearFrom && yearTo && Number(yearFrom) > Number(yearTo)) {
      setError('The first year must be earlier than or equal to the last year.')
      return
    }
    setBusy(true)
    try {
      const data = await request('search', {
        query: query.trim(),
        sources: selected,
        year_from: yearFrom ? Number(yearFrom) : null,
        year_to: yearTo ? Number(yearTo) : null,
      })
      setMode(data.corpus)
      setPublications(data.publications)
      setMissingOnly(false)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  function toggleSource(id) {
    setSelected(previous => previous.includes(id) ? previous.filter(source => source !== id) : [...previous, id])
  }

  const missing = publications.filter(record => !record.doi).length
  const visible = missingOnly ? publications.filter(record => !record.doi) : publications

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="identity"><span className="mark" aria-hidden="true">A</span><div><strong>Athena</strong><small>Literature workspace</small></div></div>
        <nav aria-label="Workspace">
          <button className={view === 'search' ? 'active' : ''} aria-current={view === 'search' ? 'page' : undefined} onClick={() => setView('search')}><Search size={18} /> Literature search</button>
          <button className={view === 'sources' ? 'active' : ''} aria-current={view === 'sources' ? 'page' : undefined} onClick={() => setView('sources')}><Database size={18} /> Databases</button>
        </nav>
        <div className="api-status" role="status"><i className={mode === 'sample' ? 'connected' : ''} />{mode === 'sample' ? 'API connected' : mode === 'connecting' ? 'Connecting to API' : 'API offline'}</div>
      </aside>

      <main>
        <div className="topline"><BookOpen size={17} aria-hidden="true" /> Research workspace <span aria-hidden="true">/</span> <strong>{view === 'search' ? 'Search' : 'Databases'}</strong></div>
        {view === 'search' ? (
          <>
            <header className="hero">
              <h1>Literature search</h1>
              <p>Build a Boolean query, narrow it by database or year, and export a bibliography for review.</p>
              <div className="orbit" aria-hidden="true"><i /><i /><i /><i /></div>
            </header>

            <form className="card form" onSubmit={search}>
              <label htmlFor="query">Boolean query</label>
              <textarea id="query" value={query} onChange={event => setQuery(event.target.value)} maxLength={4000}
                placeholder={'(explainability OR interpretability) AND "code generation"'} />
              <div className="examples" aria-label="Example queries">
                {examples.map(example => <button key={example} type="button" onClick={() => setQuery(example)} title={example}>{example}</button>)}
              </div>
              <div className="filters">
                <fieldset>
                  <legend>Databases</legend>
                  <div className="source-list">
                    {sources.map(([id, name]) => (
                      <label key={id} className="source-option"><input type="checkbox" checked={selected.includes(id)} onChange={() => toggleSource(id)} />{name}</label>
                    ))}
                  </div>
                </fieldset>
                <fieldset className="years">
                  <legend>Publication years</legend>
                  <div>
                    <input aria-label="First publication year" type="number" min="1000" max="9999" placeholder="From" value={yearFrom} onChange={event => setYearFrom(event.target.value)} />
                    <span aria-hidden="true">–</span>
                    <input aria-label="Last publication year" type="number" min="1000" max="9999" placeholder="To" value={yearTo} onChange={event => setYearTo(event.target.value)} />
                  </div>
                </fieldset>
              </div>
              <div className="form-end">
                <span className="form-tip">Use AND, OR, NOT, quotes, or parentheses.</span>
                <button type="submit" className="primary" disabled={busy || mode === 'connecting'}><Search size={18} />{busy ? 'Searching…' : 'Search corpus'}<ArrowRight size={17} aria-hidden="true" /></button>
              </div>
              {error && <p className="error" role="alert">{error}</p>}
            </form>

            <section aria-labelledby="results-title" className="results">
              <div className="section-head">
                <div><h2 id="results-title">Publications</h2><p role="status">{mode === 'sample' ? 'Sample corpus · ' : ''}{publications.length} records</p></div>
                <button className="secondary" disabled={!visible.length} onClick={() => exportCsv(visible)}><ArrowDownToLine size={17} /> Export CSV</button>
              </div>
              <div className="result-filters" aria-label="Filter results">
                <button aria-pressed={!missingOnly} onClick={() => setMissingOnly(false)}>All records <span>{publications.length}</span></button>
                <button aria-pressed={missingOnly} onClick={() => setMissingOnly(true)}>Missing DOI <span>{missing}</span></button>
              </div>
              <div className="card table-wrap">
                {visible.length ? (
                  <table>
                    <thead><tr><th scope="col">Rank</th><th scope="col">Publication</th><th scope="col">Sources</th><th scope="col">DOI</th></tr></thead>
                    <tbody>{visible.map(record => (
                      <tr key={record.id}>
                        <td className="rank">{String(record.rank).padStart(2, '0')}</td>
                        <td><strong>{record.title}</strong><small>{record.authors.join(', ')} · {record.venue} · {record.year}</small></td>
                        <td><div className="chips">{record.sources.map(id => <span key={id}>{sourceNames[id]}</span>)}</div></td>
                        <td className="identifier">{record.doi ?? <span>Missing</span>}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                ) : <div className="empty"><FileSearch size={28} aria-hidden="true" /><p>{mode === 'connecting' ? 'Loading the corpus…' : mode === 'offline' ? 'Connect the local API to load the corpus.' : 'No publications match these filters.'}</p></div>}
              </div>
            </section>
          </>
        ) : (
          <>
            <header className="hero"><h1>Databases</h1><p>Sources in the locked TOSEM acquisition plan.</p></header>
            <ul className="database-grid">
              {sources.map(([id, name]) => (
                <li className="card" key={id}><Database size={20} aria-hidden="true" /><h2>{name}</h2><p>{id === 'acm' ? 'Authorized citation export' : 'Publisher metadata API'}</p></li>
              ))}
            </ul>
          </>
        )}
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
