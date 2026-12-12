import { useEffect, useState } from 'react'
import { analyseOffer, getKeywordChoice, getLastSearch, saveKeywordChoice, streamInternships, warmSearch } from './api'
import type { AgentStep, CvChange, CvInterests, InternshipSearch, KeywordChoice, LastSearch, SearchEvent, SearchHit } from './types'

export interface SearchRun {
  cvId: string
  mode: 'query' | 'profile'
  query: string
  location: string
  target: number
  started: number
  hits: SearchHit[]
  found: number | null
  queued: string[]
  analysed: string[]
  steps: AgentStep[]
  interests: CvInterests | null
  result: InternshipSearch | null
  error: string | null
  /** Shown again from the account's latest results (end time of that search). */
  restored?: number
  /** Offers that the background search added to the restored results. */
  fresh?: string[]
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
  /** Every relevant offer found was analysed or hidden: the sources are read again at this time. */
  refreshAt: number | null
  /** A new CV version replaced the one of the results: what changed and what the search did. */
  update: { change: CvChange | null; action: 'new-search' | 'rescored' } | null
  /** Results of a previous CV version are being updated: the page must not start its own search. */
  switching: boolean
  start: (query: string | null) => Promise<void>
  /** Keywords removed from or added to the search from the CV (kept by account). */
  choice: KeywordChoice
  /** The latest results are being read from the account (the page waits before searching). */
  restoring: boolean
  /** A search runs in the background behind the results on screen (new offers merge in). */
  refreshing: boolean
  /** Remove (`remove`) or add a keyword, save the choice, then search again from the CV. */
  editKeyword: (word: string, remove: boolean) => Promise<void>
}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase()
/** As many keywords as the server accepts (app/search/profile.py MAX_CHOSEN). */
export const MAX_KEYWORDS = 8

/** Offers analysed ahead, beyond the number shown: one replaces at once an offer the
 * candidate applied to or hid, then the next one is analysed in the background. */
export const RESERVE = 3
/** The analysis goes on in the background after the first results, up to this many analysed
 * offers per search (user's request 2026-12-12): the list grows with the best scores. */
export const CONTINUE = 30
/** The sources are cached 1 h on the server: reading them again sooner finds nothing new. */
const REFRESH_MS = 60 * 60 * 1000

function fromLast(last: LastSearch): SearchRun {
  const { result } = last
  return {
    cvId: last.cv_id, mode: result.mode, query: result.query, location: result.location, target: last.target,
    started: last.at, hits: result.hits, found: result.found, queued: [], analysed: [], steps: result.steps,
    interests: result.interests ?? null, result, error: null, restored: last.at, fresh: [],
  }
}

/** One offer analysed by the background search: its score replaces the old one, a new offer
 * joins the list; the page orders by score, so a better one moves up at once. */
function mergeHit(run: SearchRun, hit: SearchHit, known: Set<string>): SearchRun {
  const url = hit.offer.url
  const present = run.hits.some((h) => h.offer.url === url)
  return {
    ...run,
    hits: present ? run.hits.map((h) => (h.offer.url === url ? { ...h, analysis: hit.analysis, offer: hit.offer } : h)) : [...run.hits, hit],
    fresh: known.has(url) || run.fresh?.includes(url) ? run.fresh : [...(run.fresh ?? []), url],
  }
}

/** End of the background search: its result, plus the offers on screen it did not analyse
 * again (their score is kept). */
function mergeDone(run: SearchRun, result: InternshipSearch, known: Set<string>): SearchRun {
  const before = new Map(run.hits.map((h) => [h.offer.url, h]))
  const urls = new Set(result.hits.map((h) => h.offer.url))
  const hits = [
    ...result.hits.map((h) => (h.analysis ? h : { ...h, analysis: before.get(h.offer.url)?.analysis ?? null })),
    ...run.hits.filter((h) => h.analysis && !urls.has(h.offer.url)),
  ]
  const fresh = hits.filter((h) => h.analysis && !known.has(h.offer.url)).map((h) => h.offer.url)
  return {
    ...run, hits, result: { ...result, hits }, found: result.found, steps: result.steps,
    interests: result.interests ?? run.interests, started: Date.now(), fresh,
  }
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
// because every score compares the offers to the CV of the search. `hidden`: offers applied
// to or removed with « Ne plus afficher » (the server excludes them from new searches too).
export function useInternshipSearch(cvId: string | null, hidden: string[], change: CvChange | null = null): SearchState {
  const [query, setQuery] = useState('')
  const [where, setWhere] = useState('Tunisie')
  const [count, setCount] = useState(10)
  const [busy, setBusy] = useState(false)
  const [run, setRun] = useState<SearchRun | null>(null)
  const [refilling, setRefilling] = useState<string | null>(null)
  const current = run && run.cvId === cvId ? run : null
  const [update, setUpdate] = useState<SearchState['update']>(null)
  const switching = Boolean(cvId && run && run.cvId !== cvId)
  const [choice, setChoice] = useState<KeywordChoice>({ added: [], removed: [] })
  const [restoring, setRestoring] = useState(true)
  const [refreshing, setRefreshing] = useState(false)

  // User's request 2026-12-12: after a reload, the offers presented last are shown at once
  // (kept with the account by the server) and a search runs behind them for offers published
  // since; a new offer or a better score joins the list as soon as it is analysed.
  useEffect(() => {
    if (!cvId) return
    if (run) return // results on screen (another CV version: see below)
    void (async () => {
      let last: LastSearch | null = null
      try { last = await getLastSearch() } catch { /* none: the page searches */ }
      if (last && last.cv_id === cvId) {
        const restored = fromLast(last)
        setCount(last.target)
        setRun((now) => now ?? restored)
        setRestoring(false)
        await refresh(restored)
      } else {
        setRestoring(false)
      }
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cvId])

  useEffect(() => {
    // the choice belongs to the account: still applied to a new CV version
    getKeywordChoice().then(setChoice).catch(() => undefined)
  }, [])

  // A new CV version (user's request 2026-12-12): applications are kept (they belong to the
  // account) and the results follow the latest CV. A large change (other search keywords,
  // target role, main fields, >= 30 % of the skills) runs a new search; a light one keeps the
  // same offers and analyses them again against the new version (the server's cache makes
  // that quick within the hour). Without a known change, a new search.
  useEffect(() => {
    if (!switching || !run || !cvId || busy || refreshing) return
    const known = change && change.cv_id === cvId ? change : null
    const previous = run
    void (async () => {
      if (known && !known.major && previous.result) {
        setUpdate({ change: known, action: 'rescored' })
        setRun({
          ...previous, cvId, started: Date.now(), queued: [], analysed: [], error: null,
          hits: previous.hits.map((h) => ({ ...h, analysis: null })),
        })
      } else {
        setUpdate({ change: known, action: 'new-search' })
        await start(previous.mode === 'profile' ? null : previous.query, previous.location)
      }
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [switching, cvId, busy, refreshing])

  // As soon as a CV is there, the sources of the spontaneous search are read in the
  // background (no LLM): opening « Recherche » then starts from the server's cache.
  useEffect(() => {
    if (cvId) void warmSearch(cvId, null, 'Tunisie', 10)
  }, [cvId])

  // The search stays active: it keeps `target + RESERVE` analysed offers that are not hidden,
  // and goes on analysing the next relevant offers up to CONTINUE (the page shows the best).
  // An offer marked « J'ai postulé » or hidden leaves the list, a reserve offer takes its
  // place at once, and the next best offer found (quick ranking > 0) is analysed behind it.
  const kept = current?.hits.filter((h) => h.analysis && !hidden.includes(h.offer.url)).length ?? 0
  const next = current?.result && kept < Math.max(current.target + RESERVE, CONTINUE)
    ? current.hits.find((h) => !h.analysis && h.prefilter > 0 && !hidden.includes(h.offer.url))
    : undefined
  useEffect(() => {
    if (!cvId || !next || busy || refreshing || refilling) return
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
  }, [cvId, next, busy, refreshing, refilling])

  // Nothing relevant left to analyse and fewer offers than chosen: the same search runs again
  // once the sources may hold new offers (their 1 h cache has expired).
  const exhausted = Boolean(current?.result && !busy && !refreshing && !refilling && !next && kept < current.target)
  const refreshAt = exhausted && current ? current.started + REFRESH_MS : null
  useEffect(() => {
    if (refreshAt === null || !current) return
    const timer = window.setTimeout(() => { void refresh(current) }, Math.max(0, refreshAt - Date.now()))
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshAt])

  // User's request 2026-12-12: the keywords read from the CV can be removed or completed. The
  // server keeps the choice and applies it; offers already analysed keep their score (cache),
  // new ones are analysed. An added word is searched, never counted as a CV skill.
  async function editKeyword(word: string, remove: boolean) {
    const text = word.trim()
    if (busy || refreshing || text.length < 2 || text.length > 40) return
    const added = choice.added.filter((w) => !same(w, text))
    const removed = choice.removed.filter((w) => !same(w, text))
    const wasAdded = choice.added.some((w) => same(w, text))
    const next: KeywordChoice = remove
      ? { added, removed: wasAdded ? removed : [...removed, text] }
      : { added: choice.removed.some((w) => same(w, text)) ? added : [...added, text], removed }
    if (next.added.length > MAX_KEYWORDS) return
    const shown = current?.interests?.keywords ?? []
    const keywords = remove
      ? shown.filter((w) => !same(w, text))
      : [...shown.filter((w) => !same(w, text)), text].slice(0, MAX_KEYWORDS)
    const previous = choice
    setChoice(next)
    try {
      await saveKeywordChoice(next)
    } catch (e) {
      setChoice(previous)
      const error = e instanceof Error ? e.message : 'Erreur inattendue.'
      setRun((now) => (now ? { ...now, error: `Mots-clés non enregistrés : ${error}` } : now))
      return
    }
    await start(null, undefined, keywords)
  }

  // The same search as `base`, in the background: the results on screen stay and are merged.
  async function refresh(base: SearchRun) {
    if (!cvId || busy || refreshing) return
    setRefreshing(true)
    const known = new Set(base.hits.filter((h) => h.analysis).map((h) => h.offer.url))
    let found: SearchHit[] = []
    const mine = (now: SearchRun | null): now is SearchRun => Boolean(now && now.cvId === cvId)
    try {
      const exclude = hidden.filter((key) => key.startsWith('https://'))
      await streamInternships(cvId, base.mode === 'profile' ? null : base.query, base.location, base.target, exclude, (event) => {
        if (event.type === 'candidates') found = event.hits
        if (event.type === 'analysed') {
          const hit = found.find((h) => h.offer.url === event.url)
          if (!hit) return
          const analysed = { ...hit, analysis: event.analysis, offer: { ...hit.offer, logo: event.logo } }
          setRun((now) => (mine(now) ? mergeHit(now, analysed, known) : now))
        }
        if (event.type === 'done') setRun((now) => (mine(now) ? mergeDone(now, event.result, known) : now))
      })
    } catch {
      // the results on screen stay; the next reload or the hourly refresh tries again
    } finally {
      setRefreshing(false)
    }
  }

  async function start(raw: string | null, place?: string, keywords?: string[]) {
    const text = raw?.trim() ?? ''
    if (!cvId || busy || refreshing || (raw !== null && text.length < 2)) return
    if (!switching) setUpdate(null) // a search the candidate starts: no longer an update
    if (raw !== null) setQuery(text)
    const location = place ?? (where.trim() || 'Tunisie')
    setBusy(true)
    setRun({
      cvId, mode: raw === null ? 'profile' : 'query', query: text, location, target: count, started: Date.now(),
      hits: [], found: null, queued: [], analysed: [], steps: [], result: null, error: null,
      // edited keywords: the reading stays on screen until the server sends it again
      interests: keywords && current?.interests ? { ...current.interests, keywords } : null,
    })
    try {
      const exclude = hidden.filter((key) => key.startsWith('https://'))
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
    refreshAt,
    update: current ? update : null,
    switching,
    start: (raw) => start(raw),
    choice,
    editKeyword,
    restoring,
    refreshing,
  }
}
