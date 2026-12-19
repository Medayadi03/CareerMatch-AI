import { useEffect, useState } from 'react'
import { deleteCv, evaluateAts, extractCv, extractOffer, getCv, getCvChange, matchCv, openSubject, semanticMatch, type Me, type OfferInput } from './api'
import Navbar from './components/Navbar'
import Account from './pages/Account'
import Coach from './pages/Coach'
import CvDashboard from './pages/CvDashboard'
import Home from './pages/Home'
import JobSearch from './pages/JobSearch'
import OfferMatch, { type Analysis } from './pages/OfferMatch'
import { useRoute } from './routes'
import { useApplied } from './useApplied'
import { useDismissed } from './useDismissed'
import { useImports } from './useImports'
import { useCompanySearch } from './useCompanySearch'
import { useInternshipSearch } from './useInternshipSearch'
import { useSubjects } from './useSubjects'
import type { AtsReport, CvChange, CvResult, OfferResult } from './types'

const MAX_BYTES = 10 * 1024 * 1024
// Before accounts, the CV id was kept in this browser; the account now knows its CV.
const LEGACY_CV_KEY = 'careermatch.cv'

interface Props {
  me: Me
  online: boolean | null
  onSignOut: () => void
  onDeleted: () => void
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Erreur inattendue.'
}

/** The signed-in candidate's app: mounted once per account (see Root). */
export default function App({ me, online, onSignOut, onDeleted }: Props) {
  const [route, go] = useRoute()
  const [cv, setCv] = useState<CvResult | null>(null)
  const [restoring, setRestoring] = useState(me.cv_id !== null)
  const [cvAts, setCvAts] = useState<AtsReport | null>(null)
  const [cvBusy, setCvBusy] = useState(false)
  const [cvError, setCvError] = useState<string | null>(null)
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const [offerBusy, setOfferBusy] = useState(false)
  const [offerError, setOfferError] = useState<string | null>(null)
  const applied = useApplied()
  const dismissed = useDismissed()
  const [cvChange, setCvChange] = useState<CvChange | null>(null)
  const search = useInternshipSearch(
    cv?.document_id ?? null,
    [...applied.list.map((a) => a.key), ...dismissed.list.map((d) => d.key)],
    cvChange,
  )
  const company = useCompanySearch(cv?.document_id ?? null)
  const imports = useImports(cv?.document_id ?? null)
  const subjects = useSubjects(cv?.document_id ?? null)

  // Reopen the account's CV once, at sign-in (kept in the local database).
  useEffect(() => {
    try { window.localStorage.removeItem(LEGACY_CV_KEY) } catch { /* private mode */ }
    const id = me.cv_id
    if (!id) return
    let active = true
    getCv(id)
      .then(async (saved) => {
        if (!active) return
        setCv(saved)
        setCvAts(await evaluateAts(saved.document_id).catch(() => null))
      })
      .catch(() => undefined)  // outdated schema or server down: the candidate uploads again
      .finally(() => { if (active) setRestoring(false) })
    return () => { active = false }
  }, [me.cv_id])

  async function onDeleteCv() {
    if (!cv) return
    await deleteCv(cv.document_id)
    setCv(null)
    setCvAts(null)
    setAnalysis(null)
    go('accueil')
  }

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
      // One CV per account: the server deletes the previous analysis once the new one is saved.
      // Applications stay (they belong to the account); the change decides how the search
      // follows: a new search, or the same offers rescored with the new version.
      const result = await extractCv(file)
      const change = await getCvChange().catch(() => null)
      setCvChange(change && change.cv_id === result.document_id ? change : null)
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
    await analyseOffer(() => extractOffer(input))
  }

  // A subject read in a PDF: its kept extraction opens in « CV × Offre » (no new extraction).
  async function onSubject(documentId: string, index: number) {
    go('offre')
    await analyseOffer(() => openSubject(documentId, index))
  }

  async function analyseOffer(read: () => Promise<OfferResult>) {
    if (!cv) return
    setOfferError(null)
    setOfferBusy(true)
    try {
      const offer = await read()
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
      <Navbar route={route} hasCv={cv !== null} online={online} account={me.user} onSignIn={() => undefined} onSignOut={onSignOut} />
      <main id="contenu">
        {route === 'accueil' && <Home busy={cvBusy} error={cvError} hasCv={cv !== null} onCv={onCv} />}
        {route === 'cv' && <CvDashboard cv={cv} ats={cvAts} restoring={restoring} onDelete={onDeleteCv} />}
        {route === 'offre' && (
          <OfferMatch hasCv={cv !== null} busy={offerBusy} error={offerError} analysis={analysis} onSubmit={onOffer}
            subjects={subjects} applied={applied} onSubject={(id, index) => void onSubject(id, index)} onBack={() => setAnalysis(null)} />
        )}
        {route === 'recherche' && (
          <JobSearch
            cvId={cv?.document_id ?? null}
            suggestions={suggestions}
            onAnalyse={(text) => { go('offre'); void onOffer({ kind: 'texte', text }) }}
            search={search}
            company={company}
            imports={imports}
            applied={applied}
            dismissed={dismissed}
            subjects={subjects.good}
            onSubject={(id, index) => void onSubject(id, index)}
          />
        )}
        {route === 'coach' && <Coach />}
        {route === 'compte' && (
          <Account account={me.user} hasCv={cv !== null} applications={applied.list.length} onSignOut={onSignOut} onDeleted={onDeleted} />
        )}
      </main>
    </>
  )
}
