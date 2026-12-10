import { useState } from 'react'
import { streamInternships } from './api'
import type { AgentStep, CvInterests, InternshipSearch, SearchEvent, SearchHit } from './types'

export interface SearchRun {
  cvId: string
  mode: 'query' | 'profile'
  query: string
  location: string
  hits: SearchHit[]
  found: number | null
  queued: string[]
  analysed: string[]
  steps: AgentStep[]
  interests: CvInterests | null
  result: InternshipSearch | null
  error: string | null
}

export interface SearchState {
  query: string
  setQuery: (value: string) => void
  where: string
  setWhere: (value: string) => void
  count: number
  setCount: (value: number) => void
  busy: boolean
  run: SearchRun | null
  start: (query: string | null) => Promise<void>
}

function apply(run: SearchRun, event: SearchEvent): SearchRun {
  switch (event.type) {
    case 'step':
      return { ...run, steps: [...run.steps, event.step] }
    case 'candidates':
      return { ...run, found: event.found, queued: event.queued, hits: event.hits, interests: event.interests }
    case 'analysed':
      return {
        ...run,
        analysed: [...run.analysed, event.url],
        hits: run.hits.map((hit) => (hit.offer.url === event.url
          ? { ...hit, analysis: event.analysis, offer: { ...hit.offer, logo: event.logo } }
          : hit)),
      }
    case 'done':
      return {
        ...run,
        result: event.result,
        hits: event.result.hits,
        found: event.result.found,
        interests: event.result.interests ?? run.interests,
      }
    case 'error':
      return { ...run, error: `La recherche s’est interrompue (${event.message}).` }
  }
}

// Held by App, not by the page: the results survive a visit to « CV × Offre » and stay until
// the next search. Memory only (no localStorage), and hidden when another CV is analysed,
// because every score compares the offers to the CV of the search.
export function useInternshipSearch(cvId: string | null): SearchState {
  const [query, setQuery] = useState('')
  const [where, setWhere] = useState('Tunisie')
  const [count, setCount] = useState(10)
  const [busy, setBusy] = useState(false)
  const [run, setRun] = useState<SearchRun | null>(null)

  async function start(raw: string | null) {
    const text = raw?.trim() ?? ''
    if (!cvId || busy || (raw !== null && text.length < 2)) return
    if (raw !== null) setQuery(text)
    const location = where.trim() || 'Tunisie'
    setBusy(true)
    setRun({
      cvId, mode: raw === null ? 'profile' : 'query', query: text, location,
      hits: [], found: null, queued: [], analysed: [], steps: [], interests: null, result: null, error: null,
    })
    try {
      await streamInternships(cvId, raw === null ? null : text, location, count, (event) => {
        setRun((current) => (current ? apply(current, event) : current))
      })
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Erreur inattendue.'
      const error = message.includes('CV inconnu') ? `${message} Redéposez votre CV.` : message
      setRun((current) => (current ? { ...current, error } : current))
    } finally {
      setBusy(false)
    }
  }

  return {
    query, setQuery, where, setWhere, count, setCount, busy,
    run: run && run.cvId === cvId ? run : null,
    start,
  }
}
