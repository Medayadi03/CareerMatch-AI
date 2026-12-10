// Typed client of the CareerMatch backend. Nothing is stored in the browser: the CV and the
// offer stay in memory on the page and in the backend's short-lived analysis store.
import type { AtsReport, CvResult, MatchResult, OfferResult, OfferVerdict, SearchEvent, SearchResult, SemanticReport, SourceOffer } from './types'

// Unset (npm run dev): the backend on localhost:8000. Empty (Docker build): same origin.
export const apiUrl = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '')

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init: RequestInit, timeoutMs: number): Promise<T> {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetch(`${apiUrl}${path}`, { ...init, signal: controller.signal })
    const body: unknown = await response.json().catch(() => null)
    if (!response.ok) {
      const detail = body && typeof body === 'object' && 'detail' in body ? body.detail : null
      const message = detail && typeof detail === 'object' && 'message' in detail
        ? String(detail.message)
        : `Erreur ${response.status}`
      throw new ApiError(response.status, message)
    }
    return body as T
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError(0, 'Le serveur met trop de temps à répondre. Réessayez.')
    }
    if (error instanceof ApiError) throw error
    throw new ApiError(0, 'Serveur injoignable : vérifiez que le backend est démarré.')
  } finally {
    window.clearTimeout(timeout)
  }
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export async function isReady(): Promise<boolean> {
  try {
    const body = await call<{ status?: string }>('/api/v1/health/ready', {}, 5000)
    return body.status === 'ready'
  } catch {
    return false
  }
}

export function extractCv(file: File): Promise<CvResult> {
  const form = new FormData()
  form.append('file', file)
  return call('/api/v1/cv/extract', { method: 'POST', body: form }, 240_000)
}

export type OfferInput =
  | { kind: 'texte'; text: string }
  | { kind: 'pdf' | 'image'; file: File }

export function extractOffer(input: OfferInput): Promise<OfferResult> {
  const form = new FormData()
  form.append('source_type', input.kind)
  if (input.kind === 'texte') form.append('text', input.text)
  else form.append('file', input.file)
  // An image is read by the local VLM, then the extraction model reloads: on a 6 GB GPU the
  // two models swap, measured 176-188 s (2026-12-07). Server bounds: OCR 30 s + VLM 120 s +
  // extraction; the browser waits a little longer than their sum.
  const timeout = input.kind === 'image' ? 420_000 : 180_000
  return call('/api/v1/offers/extract', { method: 'POST', body: form }, timeout)
}

// The saved CV, reopened without a new analysis (404 once deleted or outdated).
export function getCv(cvId: string): Promise<CvResult> {
  return call(`/api/v1/cv/${encodeURIComponent(cvId)}`, { method: 'GET' }, 15_000)
}

export async function deleteCv(cvId: string): Promise<void> {
  const response = await fetch(`${apiUrl}/api/v1/cv/${encodeURIComponent(cvId)}`, { method: 'DELETE' })
  if (!response.ok && response.status !== 404) throw new ApiError(response.status, 'Suppression impossible. Réessayez.')
}

export function evaluateAts(cvId: string, offerId?: string): Promise<AtsReport> {
  return call('/api/v1/ats', json({ cv_id: cvId, offer_id: offerId ?? null }), 60_000)
}

export function matchCv(cvId: string, offerId: string): Promise<MatchResult> {
  return call('/api/v1/match', json({ cv_id: cvId, offer_id: offerId, language: 'fr' }), 180_000)
}

export function semanticMatch(cvId: string, offerId: string): Promise<SemanticReport> {
  return call('/api/v1/semantic', json({ cv_id: cvId, offer_id: offerId }), 120_000)
}

export function searchCv(cvId: string, query: string): Promise<SearchResult> {
  return call('/api/v1/semantic/search', json({ cv_id: cvId, query }), 60_000)
}

// Same search, streamed as NDJSON (one JSON event per line): the page shows the candidate
// offers at once, then each score as soon as the local LLM has read that offer.
export async function streamInternships(
  cvId: string,
  query: string | null,
  location: string,
  analyse: number,
  exclude: string[],
  onEvent: (event: SearchEvent) => void,
): Promise<void> {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 600_000)
  try {
    const response = await fetch(`${apiUrl}/api/v1/search/internships/stream`, {
      ...json({ cv_id: cvId, query, location, analyse, exclude }),
      signal: controller.signal,
    })
    if (!response.ok || !response.body) {
      const body: unknown = await response.json().catch(() => null)
      const detail = body && typeof body === 'object' && 'detail' in body ? body.detail : null
      const message = detail && typeof detail === 'object' && 'message' in detail
        ? String(detail.message)
        : `Erreur ${response.status}`
      throw new ApiError(response.status, message)
    }
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffer = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += value
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''
      for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as SearchEvent)
    }
    if (buffer.trim()) onEvent(JSON.parse(buffer) as SearchEvent)
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError(0, 'La recherche a dépassé 10 minutes. Réessayez.')
    }
    if (error instanceof ApiError) throw error
    throw new ApiError(0, 'Serveur injoignable : vérifiez que le backend est démarré.')
  } finally {
    window.clearTimeout(timeout)
  }
}

export interface ImportedOfferInput { text: string; title: string | null; company: string | null; url: string | null }

// One offer the candidate sent from a LinkedIn page they were reading (one-click import):
// the same analysis as the agent's offers.
export function analyseImported(cvId: string, offer: ImportedOfferInput): Promise<OfferVerdict> {
  return call('/api/v1/search/imported', json({ cv_id: cvId, ...offer }), 180_000)
}

// One offer of the search, listed but not yet analysed: it takes the place of an offer the
// candidate applied to, so the number of analysed offers stays the one they chose.
export function analyseOffer(cvId: string, offer: SourceOffer): Promise<{ analysis: OfferVerdict; logo: string | null }> {
  return call('/api/v1/search/offer', json({ cv_id: cvId, offer }), 180_000)
}
