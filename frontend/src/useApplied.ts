import { useEffect, useState } from 'react'
import { listApplications, removeApplication, saveApplication } from './api'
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
  error: string | null
  has: (key: string) => boolean
  mark: (application: Omit<Application, 'applied'>) => void
  unmark: (key: string) => void
}

// Kept on the server under the account (GET/PUT/DELETE /api/v1/me/applications), so the
// list follows the candidate from one sign-in to the next and the search never shows an
// offer they applied to again. Before accounts, it lived in this browser: moved once.
const LEGACY_KEY = 'careermatch.applied'

/** Same key for the same offer: its link, or the import id when the offer has no link. */
export function applicationKey(url: string | null, fallback: string): string {
  return url || `import:${fallback}`
}

function legacy(): Application[] {
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(LEGACY_KEY) ?? '[]')
    return Array.isArray(parsed)
      ? (parsed as Application[]).filter((a) => a && typeof a.key === 'string' && typeof a.title === 'string')
      : []
  } catch {
    return []
  }
}

export function useApplied(): AppliedState {
  const [list, setList] = useState<Application[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const old = legacy()
        for (const application of old) await saveApplication(application).catch(() => undefined)
        if (old.length) window.localStorage.removeItem(LEGACY_KEY)
        const saved = await listApplications<Application>()
        if (active) setList(saved)
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : 'Candidatures indisponibles.')
      }
    })()
    return () => { active = false }
  }, [])

  // Optimistic: the page changes at once, and comes back if the server refuses.
  const change = async (next: Application[], request: () => Promise<unknown>) => {
    const before = list
    setList(next)
    setError(null)
    try {
      await request()
    } catch (e) {
      setList(before)
      setError(e instanceof Error ? e.message : 'Enregistrement impossible.')
    }
  }

  return {
    list,
    error,
    has: (key) => list.some((a) => a.key === key),
    mark: (application) => {
      const stamped = { ...application, applied: Date.now() }
      void change([stamped, ...list.filter((a) => a.key !== application.key)], () => saveApplication(stamped))
    },
    unmark: (key) => void change(list.filter((a) => a.key !== key), () => removeApplication(key)),
  }
}
