import { useState } from 'react'
import type { OfferVerdict, SourceOffer } from './types'

/** An offer the candidate marked « J'ai postulé » (applied, or sent an application email). */
export interface Application {
  key: string
  source: SourceOffer['source']
  url: string | null
  title: string
  company: string | null
  location: string | null
  logo: string | null
  score: number | null
  verdict: OfferVerdict['verdict'] | null
  applied: number
}

export interface AppliedState {
  list: Application[]
  has: (key: string) => boolean
  mark: (application: Omit<Application, 'applied'>) => void
  unmark: (key: string) => void
}

// Kept in this browser only (never sent to the server, except the offer links so that a new
// search skips them): public offer details, the date and the score seen when applying.
const KEY = 'careermatch.applied'
const MAX = 300

/** Same key for the same offer: its link, or the import id when the offer has no link. */
export function applicationKey(url: string | null, fallback: string): string {
  return url || `import:${fallback}`
}

function load(): Application[] {
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(parsed)
      ? (parsed as Application[]).filter((a) => a && typeof a.key === 'string' && typeof a.title === 'string').slice(0, MAX)
      : []
  } catch {
    return []
  }
}

function save(list: Application[]) {
  try { window.localStorage.setItem(KEY, JSON.stringify(list)) } catch { /* storage full or disabled */ }
}

export function useApplied(): AppliedState {
  const [list, setList] = useState<Application[]>(load)
  const update = (change: (current: Application[]) => Application[]) => setList((current) => {
    const next = change(current).slice(0, MAX)
    save(next)
    return next
  })
  return {
    list,
    has: (key) => list.some((a) => a.key === key),
    mark: (application) => update((current) => [
      { ...application, applied: Date.now() },
      ...current.filter((a) => a.key !== application.key),
    ]),
    unmark: (key) => update((current) => current.filter((a) => a.key !== key)),
  }
}
