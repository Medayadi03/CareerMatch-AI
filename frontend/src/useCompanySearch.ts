import { useEffect, useRef, useState } from 'react'
import { analyseOffer, getLastCompany, searchCompany } from './api'
import type { CompanySearchResult, OtherSubject } from './types'

export const GOOD = 45 // same threshold as the server (app/search/company.py RELEVANT)

export interface CompanySearchState {
  name: string
  setName: (name: string) => void
  busy: boolean
  error: string | null
  result: CompanySearchResult | null
  opening: string | null
  find: () => Promise<void>
  analyse: (other: OtherSubject) => Promise<void>
}

// Held by App, not by the page (user's request 2026-12-18): the company search and its
// results stay while the candidate opens an analysis or another page, and a search started
// keeps running behind. After a reload, the last company search comes back from the server
// (kept with the account, replaced by the next one, dropped with the CV).
export function useCompanySearch(cvId: string | null): CompanySearchState {
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [found, setFound] = useState<{ cvId: string; result: CompanySearchResult } | null>(null)
  const [opening, setOpening] = useState<string | null>(null)
  const restored = useRef<string | null>(null)
  const result = found && found.cvId === cvId ? found.result : null

  useEffect(() => {
    if (!cvId || restored.current === cvId) return
    restored.current = cvId
    getLastCompany()
      .then((last) => {
        if (!last || last.cv_id !== cvId) return
        setFound((now) => now ?? { cvId, result: last.result })
        setName((now) => now || last.result.company)
      })
      .catch(() => undefined) // nothing kept: the page waits for a search
  }, [cvId])

  async function find() {
    const asked = name.trim()
    if (!cvId || asked.length < 2 || busy) return
    setBusy(true)
    setError(null)
    try {
      setFound({ cvId, result: await searchCompany(cvId, asked) })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Recherche impossible.')
    } finally {
      setBusy(false)
    }
  }

  async function analyse(other: OtherSubject) {
    if (!cvId || !result) return
    setOpening(other.offer.url)
    try {
      const { analysis, logo } = await analyseOffer(cvId, other.offer)
      const offer = { ...other.offer, logo: logo ?? other.offer.logo }
      const score = analysis.assessable ? analysis.score : null
      setFound((now) => {
        if (!now || now.cvId !== cvId) return now
        const kept = now.result
        const good = score != null && score >= GOOD
        const others = kept.others
          .map((o) => (o.offer.url === offer.url ? { ...o, offer, score } : o))
          .filter((o) => !good || o.offer.url !== offer.url)
        const relevant = good
          ? [...kept.relevant, { rank: 0, offer, prefilter: 0, query_terms: [], cv_skills: [], cv_fields: [], analysis }]
              .sort((a, b) => (b.analysis?.score ?? 0) - (a.analysis?.score ?? 0))
          : kept.relevant
        return { cvId, result: { ...kept, relevant, others } }
      })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Analyse impossible.')
    } finally {
      setOpening(null)
    }
  }

  return { name, setName, busy, error, result, opening, find, analyse }
}
