import { useEffect, useState } from 'react'
import { analyseImported, listImports, removeImports, saveImport } from './api'
import type { OfferVerdict } from './types'

/** An offer the candidate sent from a LinkedIn page they were reading. */
export interface ImportedOffer {
  id: string
  url: string | null
  title: string | null
  company: string | null
  text: string
  received: number
}

export interface ImportAnalysis {
  status: 'analysing' | 'done' | 'error'
  analysis: OfferVerdict | null
  error: string | null
}

export interface ImportsState {
  offers: ImportedOffer[]
  analyses: Record<string, ImportAnalysis>
  remove: (id: string) => void
  clear: () => void
}

// Offer texts only (public job ads, no personal data), kept on the server under the account
// (/api/v1/me/imports, 30 at most); the analyses are recomputed per CV. Before accounts they
// lived in this browser: moved once.
const LEGACY_KEY = 'careermatch.imports'
const MAX_OFFERS = 30
export const IMPORT_PREFIX = '#importer='

function legacy(): ImportedOffer[] {
  try {
    const raw = window.localStorage.getItem(LEGACY_KEY)
    const parsed: unknown = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? (parsed as ImportedOffer[]).slice(0, MAX_OFFERS) : []
  } catch {
    return []
  }
}

function clean(value: unknown, max: number): string | null {
  return typeof value === 'string' && value.trim() ? value.trim().slice(0, max) : null
}

/** Reads '#importer=<json>' written by the bookmarklet; untrusted data, validated here. */
export function parseImport(hash: string): ImportedOffer | null {
  if (!hash.startsWith(IMPORT_PREFIX)) return null
  try {
    const data: unknown = JSON.parse(decodeURIComponent(hash.slice(IMPORT_PREFIX.length)))
    if (!data || typeof data !== 'object') return null
    const fields = data as Record<string, unknown>
    const text = clean(fields.text, 20_000)
    if (!text || text.length < 40) return null
    let url = clean(fields.url, 500)
    try {
      const parsed = url ? new URL(url) : null
      url = parsed && parsed.protocol === 'https:' && /(^|\.)linkedin\.com$/.test(parsed.hostname) ? parsed.href : null
    } catch {
      url = null
    }
    return {
      id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
      url,
      title: clean(fields.title, 200),
      company: clean(fields.company, 120),
      text,
      received: Date.now(),
    }
  } catch {
    return null
  }
}

/**
 * The bookmarklet the candidate drags to the bookmarks bar. On a LinkedIn offer they are
 * reading, it takes the selected text (or the description block) and opens CareerMatch with
 * it in the URL fragment: never sent to a server, and no request from LinkedIn's page to
 * another site. One click, one offer, the candidate's own browsing: no automated reading.
 */
export function bookmarklet(origin: string): string {
  const code = `(()=>{const t=s=>{for(const q of s){const e=document.querySelector(q);if(e&&e.innerText.trim())return e.innerText.trim()}return''};`
    + `const sel=String(getSelection()||'').trim();`
    + `const text=sel.length>200?sel:t(['.jobs-description__content','.jobs-box__html-content','#job-details','.description__text','.show-more-less-html__markup','main']);`
    + `if(text.length<40){alert('CareerMatch : description introuvable. Sélectionnez le texte de l’offre puis cliquez à nouveau.');return}`
    + `const d={url:location.origin+location.pathname,title:t(['.job-details-jobs-unified-top-card__job-title','.top-card-layout__title','h1']).slice(0,200),`
    + `company:t(['.job-details-jobs-unified-top-card__company-name','.topcard__org-name-link','.top-card-layout__second-subline a']).slice(0,120),text:text.slice(0,20000)};`
    + `window.open(${JSON.stringify(origin)}+'/${IMPORT_PREFIX}'+encodeURIComponent(JSON.stringify(d)),'careermatch')})()`
  return `javascript:${encodeURIComponent(code)}`
}

export function useImports(cvId: string | null): ImportsState {
  const [offers, setOffers] = useState<ImportedOffer[]>([])
  // Analyses are tied to the CV they compare with: another CV starts again.
  const [analyses, setAnalyses] = useState<Record<string, ImportAnalysis & { cvId: string }>>({})

  // The account's imports, then the bookmarklet's '#importer=...' (kept on the server).
  useEffect(() => {
    let active = true
    const keep = (offer: ImportedOffer) => {
      setOffers((current) => [offer, ...current.filter((o) => o.text !== offer.text)].slice(0, MAX_OFFERS))
      void saveImport(offer).catch(() => undefined)
    }
    const receive = () => {
      const offer = parseImport(window.location.hash)
      if (!offer) return
      window.history.replaceState(null, '', '#recherche')
      keep(offer)
    }
    void (async () => {
      const old = legacy()
      for (const offer of old.reverse()) await saveImport(offer).catch(() => undefined)
      if (old.length) window.localStorage.removeItem(LEGACY_KEY)
      const saved = await listImports<ImportedOffer>().catch(() => [])
      if (!active) return
      setOffers(saved)
      receive()
    })()
    window.addEventListener('hashchange', receive)
    return () => { active = false; window.removeEventListener('hashchange', receive) }
  }, [])

  const current = Object.fromEntries(
    Object.entries(analyses).filter(([, value]) => value.cvId === cvId),
  ) as Record<string, ImportAnalysis>
  const next = cvId ? offers.find((offer) => !current[offer.id]) : undefined
  const busy = Object.values(current).some((value) => value.status === 'analysing')

  // One analysis at a time (local LLM), oldest import first.
  useEffect(() => {
    if (!cvId || !next || busy) return
    void (async () => {
      setAnalyses((all) => ({ ...all, [next.id]: { cvId, status: 'analysing', analysis: null, error: null } }))
      try {
        const analysis = await analyseImported(cvId, { text: next.text, title: next.title, company: next.company, url: next.url })
        setAnalyses((all) => ({ ...all, [next.id]: { cvId, status: 'done', analysis, error: null } }))
      } catch (e) {
        const error = e instanceof Error ? e.message : 'Analyse impossible.'
        setAnalyses((all) => ({ ...all, [next.id]: { cvId, status: 'error', analysis: null, error } }))
      }
    })()
  }, [cvId, next, busy])

  return {
    offers,
    analyses: current,
    remove: (id) => { setOffers((list) => list.filter((o) => o.id !== id)); void removeImports(id).catch(() => undefined) },
    clear: () => { setOffers([]); void removeImports().catch(() => undefined) },
  }
}
