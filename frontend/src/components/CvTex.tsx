import { useState } from 'react'
import { applyTex, proposeTex } from '../api'
import type { TexProposal, TexReview } from '../types'
import { Card, Dropzone, ErrorBox, Loader } from './ui'

type Decision = 'pending' | 'accepted' | 'refused'

const KIND: Record<TexProposal['kind'], string> = {
  orthographe: 'Écriture de l’offre',
  competence: 'Compétence prouvée',
  reformulation: 'Reformulation',
}

const NOTE: Record<string, string> = {
  transferable: 'Outil proche',
  adaptable: 'Même domaine',
  missing: 'Absent',
  listed: 'Seulement listé',
}

const SECTION: Record<string, string> = {
  experience: 'Expérience', projects: 'Projets', skills: 'Compétences', other: 'Autre section',
}

const MAX_BYTES = 300_000

function download(text: string, name: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/x-tex;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

function ProposalCard({ proposal, decision, onDecide }: {
  proposal: TexProposal; decision: Decision; onDecide: (decision: Decision) => void
}) {
  return (
    <li className={`tex-proposal ${decision}`}>
      <div className="tex-head">
        <span className={`tag ${proposal.kind}`}>{KIND[proposal.kind]}</span>
        <span className="small muted">{SECTION[proposal.section] ?? proposal.section} · ligne {proposal.line}</span>
      </div>
      <p className="tex-before"><span className="sr-only">Avant : </span>{proposal.before_text}</p>
      <p className="tex-after"><span className="sr-only">Après : </span>{proposal.after_text}</p>
      <p className="small">{proposal.reason}</p>
      {proposal.evidence.length > 0 && <p className="small muted">Preuve dans le CV : {proposal.evidence.join(' · ')}</p>}
      <details className="small">
        <summary>Voir le LaTeX</summary>
        <pre className="tex-code">- {proposal.before}{'\n'}+ {proposal.after}</pre>
      </details>
      <div className="tex-actions">
        {decision === 'pending' ? (
          <>
            <button type="button" className="btn primary small" onClick={() => onDecide('accepted')}>Accepter</button>
            <button type="button" className="btn ghost small" onClick={() => onDecide('refused')}>Refuser</button>
          </>
        ) : (
          <>
            <span className={`small ${decision === 'accepted' ? 'good-text' : 'muted'}`}>
              {decision === 'accepted' ? '✓ Acceptée' : 'Refusée : elle ne sera pas appliquée'}
            </span>
            <button type="button" className="btn ghost small" onClick={() => onDecide('pending')}>Annuler</button>
          </>
        )}
      </div>
    </li>
  )
}

/**
 * The LaTeX CV agent (docs/CV_LATEX.md): the candidate sends their own .tex, the agent
 * proposes line changes for this offer, each one accepted or refused; only the accepted
 * ones are applied, the template stays untouched. Nothing is sent outside this machine.
 */
export default function CvTex({ matchId }: { matchId: string }) {
  const [file, setFile] = useState<{ name: string; text: string } | null>(null)
  const [review, setReview] = useState<TexReview | null>(null)
  const [decisions, setDecisions] = useState<Record<string, Decision>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [refused, setRefused] = useState<{ id: string; reason: string }[]>([])

  async function onFile(chosen: File) {
    setError(null)
    setRefused([])
    if (!chosen.name.toLowerCase().endsWith('.tex')) { setError('Choisissez le fichier .tex de votre CV.'); return }
    if (chosen.size > MAX_BYTES) { setError('Fichier .tex trop volumineux (300 Ko au plus).'); return }
    setBusy(true)
    try {
      const text = await chosen.text()
      const result = await proposeTex(chosen, matchId)
      setFile({ name: chosen.name, text })
      setReview(result)
      setDecisions(Object.fromEntries(result.proposals.map((p) => [p.id, 'pending' as Decision])))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Analyse impossible.')
    } finally {
      setBusy(false)
    }
  }

  async function onDownload() {
    if (!file || !review) return
    const accepted = review.proposals.filter((p) => decisions[p.id] === 'accepted')
    setError(null)
    try {
      const result = await applyTex(file.text, accepted)
      setRefused(result.refused)
      download(result.tex, file.name.replace(/\.tex$/i, '') + '-ameliore.tex')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Application impossible.')
    }
  }

  const decide = (id: string, decision: Decision) => setDecisions((all) => ({ ...all, [id]: decision }))
  const count = (decision: Decision) => Object.values(decisions).filter((d) => d === decision).length

  return (
    <Card title="Améliorer mon CV LaTeX pour cette offre" className="cv-tex">
      <p className="small muted">
        Déposez le fichier <code>.tex</code> principal de votre CV (export Overleaf). L’agent propose des
        modifications ligne par ligne : écriture des technologies comme dans l’offre, compétences prouvées
        par vos projets mises en avant, phrases reformulées. Votre modèle ne change pas, aucune
        technologie absente de votre CV n’est ajoutée. Vous acceptez ou refusez chaque proposition.
      </p>
      {busy ? (
        <Loader steps={['Lecture du modèle LaTeX', 'Écriture de l’offre et compétences prouvées', 'Reformulations par le modèle local (jusqu’à 1 minute)', 'Contrôle de chaque proposition']} />
      ) : (
        <Dropzone accept=".tex,application/x-tex,text/x-tex" hint="Fichier .tex en UTF-8, 300 Ko maximum. Les fichiers inclus (\input) ne sont pas lus." onFile={(f) => void onFile(f)} />
      )}
      <ErrorBox message={error} />

      {review && !busy && (
        <div className="tex-review">
          <p>
            <strong>{review.proposals.length}</strong> proposition(s) pour « {review.offer} »
            {review.score !== null && <> · score actuel {review.score}/100</>}.
            {' '}{count('accepted')} acceptée(s), {count('refused')} refusée(s), {count('pending')} en attente.
          </p>
          {review.proposals.length === 0 && <p className="note">Aucune modification sûre trouvée : votre CV utilise déjà les mots de l’offre que vous pouvez prouver.</p>}
          <ul className="tex-proposals">
            {review.proposals.map((p) => (
              <ProposalCard key={p.id} proposal={p} decision={decisions[p.id] ?? 'pending'} onDecide={(d) => decide(p.id, d)} />
            ))}
          </ul>
          <div className="hero-actions">
            {count('pending') > 0 && (
              <button type="button" className="btn ghost" onClick={() => setDecisions((all) => Object.fromEntries(Object.entries(all).map(([id, d]) => [id, d === 'pending' ? 'accepted' : d])))}>
                Accepter les {count('pending')} restantes
              </button>
            )}
            <button type="button" className="btn primary" disabled={count('accepted') === 0} onClick={() => void onDownload()}>
              Télécharger mon CV .tex ({count('accepted')} modification{count('accepted') > 1 ? 's' : ''})
            </button>
          </div>
          {refused.length > 0 && (
            <p className="warning small">Non appliquées après nouvelle vérification : {refused.map((r) => `${r.id} (${r.reason})`).join(' ; ')}</p>
          )}

          {review.notes.length > 0 && (
            <>
              <h4 className="sub">Non ajouté à votre CV, et pourquoi</h4>
              <ul className="tex-notes">
                {review.notes.map((n) => (
                  <li key={n.requirement}><span className={`tag ${n.status}`}>{NOTE[n.status]}</span> <strong>{n.requirement}</strong> — {n.message}</li>
                ))}
              </ul>
            </>
          )}
          <details className="small">
            <summary>Étapes de l’agent et contrôles ({review.rejected.length} proposition(s) du modèle écartée(s))</summary>
            <ol>{review.steps.map((s) => <li key={s.name}>{s.name} : {s.detail} ({Math.round(s.elapsed_ms)} ms)</li>)}</ol>
            {review.rejected.length > 0 && <ul>{review.rejected.map((r, i) => <li key={`${r.line}-${i}`}>ligne {r.line} : {r.reason}</li>)}</ul>}
            <ul className="muted">{review.limits.map((l) => <li key={l}>{l}</li>)}</ul>
          </details>
        </div>
      )}
    </Card>
  )
}
