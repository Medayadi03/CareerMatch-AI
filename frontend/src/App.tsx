import { useEffect, useState } from 'react'
import { evaluateAts, extractCv, extractOffer, isReady, matchCv, semanticMatch, type OfferInput } from './api'
import Navbar from './components/Navbar'
import Coach from './pages/Coach'
import CvDashboard from './pages/CvDashboard'
import Home from './pages/Home'
import JobSearch from './pages/JobSearch'
import OfferMatch, { type Analysis } from './pages/OfferMatch'
import { useRoute } from './routes'
import { useInternshipSearch } from './useInternshipSearch'
import type { AtsReport, CvResult } from './types'

const MAX_BYTES = 10 * 1024 * 1024

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Erreur inattendue.'
}

export default function App() {
  const [route, go] = useRoute()
  const [online, setOnline] = useState<boolean | null>(null)
  // In memory only: closing the tab forgets the CV (no localStorage of personal data).
  const [cv, setCv] = useState<CvResult | null>(null)
  const [cvAts, setCvAts] = useState<AtsReport | null>(null)
  const [cvBusy, setCvBusy] = useState(false)
  const [cvError, setCvError] = useState<string | null>(null)
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const [offerBusy, setOfferBusy] = useState(false)
  const [offerError, setOfferError] = useState<string | null>(null)
  const search = useInternshipSearch(cv?.document_id ?? null)

  useEffect(() => {
    let active = true
    const check = async () => { const ready = await isReady(); if (active) setOnline(ready) }
    void check()
    const interval = window.setInterval(() => void check(), 15000)
    return () => { active = false; window.clearInterval(interval) }
  }, [])

  async function onCv(file: File) {
    setCvError(null)
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
      setCvError('Choisissez un fichier PDF.')
      return
    }
    if (file.size > MAX_BYTES) {
      setCvError('Le fichier dépasse 10 Mo.')
      return
    }
    setCvBusy(true)
    try {
      const result = await extractCv(file)
      setCv(result)
      setAnalysis(null)
      setCvAts(await evaluateAts(result.document_id).catch(() => null))
      go('cv')
    } catch (error) {
      setCvError(message(error))
    } finally {
      setCvBusy(false)
    }
  }

  async function onOffer(input: OfferInput) {
    if (!cv) return
    setOfferError(null)
    if (input.kind !== 'texte' && input.file.size > MAX_BYTES) {
      setOfferError('Le fichier dépasse 10 Mo.')
      return
    }
    setOfferBusy(true)
    try {
      const offer = await extractOffer(input)
      // ATS (0 token) and the senior review (1 local LLM call) run side by side.
      // The semantic layer (local embeddings, 0 LLM token) runs alongside.
      const [ats, match, semantic] = await Promise.allSettled([
        evaluateAts(cv.document_id, offer.offer_id),
        matchCv(cv.document_id, offer.offer_id),
        semanticMatch(cv.document_id, offer.offer_id),
      ])
      setAnalysis({
        offer,
        ats: ats.status === 'fulfilled' ? ats.value : null,
        match: match.status === 'fulfilled' ? match.value : null,
        matchError: match.status === 'rejected' ? message(match.reason) : null,
        semantic: semantic.status === 'fulfilled' ? semantic.value : null,
        semanticError: semantic.status === 'rejected' ? message(semantic.reason) : null,
      })
    } catch (error) {
      const text = message(error)
      // The backend keeps analyses for a limited time: ask for a new upload when expired.
      setOfferError(text.includes('CV inconnu') ? `${text} Redéposez votre CV.` : text)
    } finally {
      setOfferBusy(false)
    }
  }

  const suggestions = cv
    ? [
        cv.candidate.target_role,
        ...cv.sections.flatMap((s) => (s.skills ? Object.values(s.skills).flat() : [])).slice(0, 4),
      ].filter((s): s is string => Boolean(s))
    : []

  return (
    <>
      <Navbar route={route} hasCv={cv !== null} online={online} />
      <main id="contenu">
        {route === 'accueil' && <Home busy={cvBusy} error={cvError} hasCv={cv !== null} onCv={onCv} />}
        {route === 'cv' && <CvDashboard cv={cv} ats={cvAts} />}
        {route === 'offre' && (
          <OfferMatch hasCv={cv !== null} busy={offerBusy} error={offerError} analysis={analysis} onSubmit={onOffer} />
        )}
        {route === 'recherche' && (
          <JobSearch
            cvId={cv?.document_id ?? null}
            suggestions={suggestions}
            onAnalyse={(text) => { go('offre'); void onOffer({ kind: 'texte', text }) }}
            search={search}
          />
        )}
        {route === 'coach' && <Coach />}
      </main>
      <footer className="footer">
        <p>CareerMatch AI · projet de fin d’études · analyse locale, aucun CV conservé.</p>
        <p className="muted small">Les scores décrivent l’adéquation d’un CV à une offre écrite, pas une probabilité d’embauche.</p>
      </footer>
    </>
  )
}
