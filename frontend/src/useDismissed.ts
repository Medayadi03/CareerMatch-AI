import { useEffect, useState } from 'react'
import { listDismissed, removeDismissed, saveDismissed } from './api'
import type { SourceOffer } from './types'

/** An offer removed with « Ne plus afficher »: no later search of the account shows it. */
export interface Dismissed {
  key: string
  source: SourceOffer['source']
  url: string | null
  title: string
  company: string | null
  dismissed: number
}

export interface DismissedState {
  list: Dismissed[]
  error: string | null
  has: (key: string) => boolean
  dismiss: (offer: Omit<Dismissed, 'dismissed'>) => void
  restore: (key: string) => void
}

// Kept on the server under the account (GET/PUT/DELETE /api/v1/me/dismissed), which also
// removes these offers from the searches it runs, whatever the page sends.
export function useDismissed(): DismissedState {
  const [list, setList] = useState<Dismissed[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    listDismissed<Dismissed>()
      .then((saved) => { if (active) setList(saved) })
      .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : 'Offres masquées indisponibles.') })
    return () => { active = false }
  }, [])

  // Optimistic: the offer leaves the page at once, and comes back if the server refuses.
  const change = async (next: Dismissed[], request: () => Promise<unknown>) => {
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
    has: (key) => list.some((d) => d.key === key),
    dismiss: (offer) => {
      const stamped = { ...offer, dismissed: Date.now() }
      void change([stamped, ...list.filter((d) => d.key !== offer.key)], () => saveDismissed(stamped))
    },
    restore: (key) => void change(list.filter((d) => d.key !== key), () => removeDismissed(key)),
  }
}
