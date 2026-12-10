import { useEffect, useState } from 'react'
import { analyseOffer, streamInternships } from './api'
import type { AgentStep, CvInterests, InternshipSearch, SearchEvent, SearchHit } from './types'

export interface SearchRun {
  cvId: string
  mode: 'query' | 'profile'
  query: string
  location: string
  target: number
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
  refilling: string | null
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
export function useInternshipSearch(cvId: string | null, applied: string[]): SearchState {
  const [query, setQuery] = useState('')
  const [where, setWhere] = useState('Tunisie')
  const [count, setCount] = useState(10)
  const [busy, setBusy] = useState(false)
  const [run, setRun] = useState<SearchRun | null>(null)
  const [refilling, setRefilling] = useState<string | null>(null)
  const current = run && run.cvId === cvId ? run : null

  // An offer marked « J'ai postulé » leaves the list: the next best offer found by the search
  // is analysed in its place, one at a time, so the candidate keeps the number they chose.
  const kept = current?.hits.filter((h) => h.analysis && !applied.includes(h.offer.url)).length ?? 0
  const next = current?.result && kept < current.target
    ? current.hits.find((h) => !h.analysis && !applied.includes(h.offer.url))
    : undefined
  useEffect(() => {
    if (!cvId || !next || busy || refilling) return
    const url = next.offer.url
    const settle = (analysis: SearchHit['analysis'], logo: string | null) => setRun((run) => run && {
      ...run,
      analysed: [...run.analysed, url],
      hits: run.hits.map((h) => (h.offer.url === url
        ? { ...h, analysis, offer: { ...h.offer, logo: logo ?? h.offer.logo } }
        : h)),
    })
    void (async () => {
      setRefilling(url)
      try {
        const { analysis, logo } = await analyseOffer(cvId, next.offer)
        settle(analysis, logo)
      } catch (e) {
        settle({
          status: 'error', score: null, verdict: null, assessable: false, mandatory: null,
          strengths: [], gaps: [], error: e instanceof Error ? e.message : 'erreur', elapsed_ms: 0,
        }, null)
      } finally {
        setRefilling(null)
      }
    })()
  }, [cvId, next, busy, refilling])

  async function start(raw: string | null) {
    const text = raw?.trim() ?? ''
    if (!cvId || busy || (raw !== null && text.length < 2)) return
    if (raw !== null) setQuery(text)
    const location = where.trim() || 'Tunisie'
    setBusy(true)
    setRun({
      cvId, mode: raw === null ? 'profile' : 'query', query: text, location, target: count,
      hits: [], found: null, queued: [], analysed: [], steps: [], interests: null, result: null, error: null,
    })
    try {
      const exclude = applied.filter((key) => key.startsWith('https://'))
      await streamInternships(cvId, raw === null ? null : text, location, count, exclude, (event) => {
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
    query, setQuery, where, setWhere, count, setCount, busy, refilling,
    run: current,
    start,
  }
}
