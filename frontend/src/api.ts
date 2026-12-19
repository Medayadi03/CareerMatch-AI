// Typed client of the CareerMatch backend. Every call carries the session cookie (HttpOnly:
// this code never sees it). Nothing personal is stored in the browser: the CV, applications
// and imports live on the server under the signed-in account (docs/AUTH.md).
import type { AtsReport, CompanySearchResult, CvChange, CvResult, KeywordChoice, LastCompanySearch, LastSearch, MatchResult, OfferResult, OfferVerdict, SearchEvent, SearchResult, SemanticReport, SourceOffer, Subject, SubjectDocument, SubjectDocumentSummary, TexApplied, TexProposal, TexReview } from './types'

// Unset (npm run dev): the backend on localhost:8000. Empty (Docker build): same origin.
export const apiUrl = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '')

// Any 401 outside the sign-in forms means the session ended (expired, signed out elsewhere,
// account deleted): the shell listens and shows the sign-in window again.
export const SESSION_ENDED = 'careermatch:session-ended'

function sessionEnded(status: number, path: string) {
  if (status === 401 && !path.startsWith('/api/v1/auth/')) window.dispatchEvent(new Event(SESSION_ENDED))
}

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
    const response = await fetch(`${apiUrl}${path}`, { ...init, credentials: 'include', signal: controller.signal })
    const body: unknown = response.status === 204 ? null : await response.json().catch(() => null)
    if (!response.ok) {
      sessionEnded(response.status, path)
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

const json = (body: unknown, method = 'POST'): RequestInit => ({
  method,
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
  try {
    await call(`/api/v1/cv/${encodeURIComponent(cvId)}`, { method: 'DELETE' }, 15_000)
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 404)) throw new ApiError(0, 'Suppression impossible. Réessayez.')
  }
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
      credentials: 'include',
      signal: controller.signal,
    })
    if (!response.ok || !response.body) {
      sessionEnded(response.status, '/api/v1/search')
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

// A company's subjects on PFE Books, each analysed for the CV (first time ~25 s per subject,
// then instant: the extraction is kept in the catalogue).
export function searchCompany(cvId: string, company: string, analyse = 10): Promise<CompanySearchResult> {
  return call('/api/v1/search/company', json({ cv_id: cvId, company, analyse }), 15 * 60_000)
}

// Reads now, in the background, the sources the next search will read (no LLM): the search
// then starts from the 1 h cache instead of waiting ~35 s for the network. Best effort.
export async function warmSearch(cvId: string, query: string | null, location: string, analyse: number): Promise<void> {
  await call('/api/v1/search/warm', json({ cv_id: cvId, query, location, analyse }), 10_000).catch(() => undefined)
}

/** The local catalogue of public offers extracted ahead (scored without the LLM). */
export interface CatalogCounts { ready: number; pending: number; failed: number; ingestion: boolean }

export function getCatalog(): Promise<CatalogCounts> {
  return call('/api/v1/search/catalog', { method: 'GET' }, 10_000)
}

// ---------------------------------------------------------------- accounts (docs/AUTH.md)

export interface Account { id: string; email: string; name: string | null; created_at: string }
export interface Me { user: Account; cv_id: string | null }

export function getMe(): Promise<Me> {
  return call('/api/v1/auth/me', { method: 'GET' }, 10_000)
}

export function signUp(form: { name: string | null; email: string; password: string; remember: boolean }): Promise<Me> {
  return call('/api/v1/auth/signup', json(form), 20_000)
}

export function signIn(form: { email: string; password: string; remember: boolean }): Promise<Me> {
  return call('/api/v1/auth/login', json(form), 20_000)
}

export async function signOut(): Promise<void> {
  await call('/api/v1/auth/logout', { method: 'POST' }, 10_000)
}

export async function deleteAccount(password: string): Promise<void> {
  await call('/api/v1/auth/account', json({ password }, 'DELETE'), 30_000)
}

export function createToken(): Promise<{ token: string; expires_at: string }> {
  return call('/api/v1/auth/token', { method: 'POST' }, 10_000)
}

// The account's lists, kept on the server (« J'ai postulé », LinkedIn imports).
export function listApplications<T>(): Promise<T[]> {
  return call('/api/v1/me/applications', { method: 'GET' }, 15_000)
}

export function saveApplication<T>(application: T): Promise<T> {
  return call('/api/v1/me/applications', json(application, 'PUT'), 15_000)
}

export async function removeApplication(key: string): Promise<void> {
  await call(`/api/v1/me/applications?key=${encodeURIComponent(key)}`, { method: 'DELETE' }, 15_000)
}

// What the latest CV version changed for the search: a new search, or the same offers rescored.
export function getCvChange(): Promise<CvChange | null> {
  return call('/api/v1/me/cv-change', { method: 'GET' }, 15_000)
}

// The latest results of the account: shown at once after a reload (null: none yet).
export function getLastCompany(): Promise<LastCompanySearch | null> {
  return call('/api/v1/me/last-company', { method: 'GET' }, 15_000)
}

export function getLastSearch(): Promise<LastSearch | null> {
  return call('/api/v1/me/last-search', { method: 'GET' }, 15_000)
}

// Search keywords the candidate removed or added: the server applies them to every search.
export function getKeywordChoice(): Promise<KeywordChoice> {
  return call('/api/v1/me/search-keywords', { method: 'GET' }, 15_000)
}

export function saveKeywordChoice(choice: KeywordChoice): Promise<KeywordChoice> {
  return call('/api/v1/me/search-keywords', json(choice, 'PUT'), 15_000)
}

// Offers removed with « Ne plus afficher »: excluded by the server from every later search.
export function listDismissed<T>(): Promise<T[]> {
  return call('/api/v1/me/dismissed', { method: 'GET' }, 15_000)
}

export function saveDismissed<T>(offer: T): Promise<T> {
  return call('/api/v1/me/dismissed', json(offer, 'PUT'), 15_000)
}

export async function removeDismissed(key: string): Promise<void> {
  await call(`/api/v1/me/dismissed?key=${encodeURIComponent(key)}`, { method: 'DELETE' }, 15_000)
}

export function listImports<T>(): Promise<T[]> {
  return call('/api/v1/me/imports', { method: 'GET' }, 15_000)
}

export function saveImport<T>(offer: T): Promise<T> {
  return call('/api/v1/me/imports', json(offer, 'PUT'), 15_000)
}

export async function removeImports(id?: string): Promise<void> {
  const query = id ? `?id=${encodeURIComponent(id)}` : ''
  await call(`/api/v1/me/imports${query}`, { method: 'DELETE' }, 15_000)
}

// ---------------------------------------------------------------- LaTeX CV agent

// Proposals for the candidate's own .tex, built on the « CV × Offre » comparison. The local
// model rewrites up to 8 sentences (about 15-30 s per batch of 4).
export function proposeTex(file: File, matchId: string): Promise<TexReview> {
  const form = new FormData()
  form.append('file', file)
  form.append('match_id', matchId)
  return call('/api/v1/cvtex/proposals', { method: 'POST', body: form }, 300_000)
}

export function applyTex(tex: string, accepted: TexProposal[]): Promise<TexApplied> {
  return call('/api/v1/cvtex/apply', json({ tex, accepted }), 30_000)
}

// ---------------------------------------------------------------- subject documents (PDF of subjects or a catalogue)

// Reading the PDF (outline, subjects, quick ranking) needs no model: a few seconds.
export function readSubjectDocument(file: File, cvId: string): Promise<SubjectDocument> {
  const form = new FormData()
  form.append('file', file)
  form.append('cv_id', cvId)
  // A scanned 120-page catalogue is read by OCR: about 30 s measured, a large margin here.
  return call('/api/v1/subjects/documents', { method: 'POST', body: form }, 15 * 60_000)
}

export function listSubjectDocuments(): Promise<SubjectDocumentSummary[]> {
  return call('/api/v1/subjects/documents', { method: 'GET' }, 15_000)
}

export function getSubjectDocument(id: string, cvId: string): Promise<SubjectDocument> {
  return call(`/api/v1/subjects/documents/${encodeURIComponent(id)}?cv_id=${encodeURIComponent(cvId)}`, { method: 'GET' }, 30_000)
}

// The first time, the local model extracts the subject (~25 s); then it is kept: instant.
export function analyseSubject(id: string, index: number, cvId: string): Promise<Subject> {
  return call(`/api/v1/subjects/documents/${encodeURIComponent(id)}/subjects/${index}/analyse`, json({ cv_id: cvId }), 180_000)
}

export function openSubject(id: string, index: number): Promise<OfferResult> {
  return call(`/api/v1/subjects/documents/${encodeURIComponent(id)}/subjects/${index}/offer`, { method: 'POST' }, 180_000)
}

export async function deleteSubjectDocument(id: string): Promise<void> {
  await call(`/api/v1/subjects/documents/${encodeURIComponent(id)}`, { method: 'DELETE' }, 15_000)
}
