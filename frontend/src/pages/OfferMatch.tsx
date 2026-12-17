import { useState } from 'react'
import type { OfferInput } from '../api'
import CvTex from '../components/CvTex'
import SubjectDocuments from '../components/SubjectDocuments'
import { Card, Chips, Dropzone, ErrorBox, Loader, ScoreRing } from '../components/ui'
import { JudgeCard } from '../components/JudgeCard'
import { SemanticCard } from '../components/Semantic'
import type { AppliedState } from '../useApplied'
import type { SubjectsState } from '../useSubjects'
import type { Adaptation, AtsReport, KeywordResult, MatchResult, OfferResult, SemanticReport, SkillLine } from '../types'
import { Corrections } from './CvDashboard'

export interface Analysis {
  offer: OfferResult
  ats: AtsReport | null
  match: MatchResult | null
  matchError: string | null
  semantic: SemanticReport | null
  semanticError: string | null
}

interface Props {
  hasCv: boolean
  busy: boolean
  error: string | null
  analysis: Analysis | null
  onSubmit: (input: OfferInput) => void
  subjects: SubjectsState
  applied: AppliedState
  /** « Analyse complète » of a subject read in a PDF (its extraction is kept: no new one). */
  onSubject: (documentId: string, index: number) => void
  /** Back from a subject's full analysis to the document's subjects. */
  onBack: () => void
}

type Kind = OfferInput['kind'] | 'document'

const ELIGIBILITY: Record<string, { label: string; tone: string }> = {
  eligible: { label: 'Éligible', tone: 'good' },
  a_verifier: { label: 'À vérifier', tone: 'mid' },
  non_eligible: { label: 'Critère bloquant non satisfait', tone: 'low' },
  offre_insuffisante: { label: 'Offre sans exigence exploitable', tone: 'mid' },
  cv_seul: { label: 'CV seul', tone: 'mid' },
}
const VERDICT: Record<string, string> = {
  fort: 'Très bon alignement', bon: 'Bon alignement', partiel: 'Alignement partiel',
  faible: 'Alignement faible', non_evaluable: 'Non évaluable',
}
const CRITERION: Record<string, string> = {
  education_level: 'Niveau d’études', experience: 'Expérience', languages: 'Langues',
  mandatory_skills: 'Compétences obligatoires', constraints: 'Contraintes',
}
const STATUS_TONE: Record<string, string> = {
  'pratiqué': 'good', 'pratiqué via le domaine': 'good', 'déclaré': 'mid',
  'outil proche': 'mid', 'certifié': 'mid', 'adaptable (même domaine)': 'mid',
  'adaptable (domaine proche)': 'mid', 'en apprentissage': 'mid', 'absent': 'low',
}

function OfferForm({ busy, onSubmit, kind, setKind }: {
  busy: boolean; onSubmit: (input: OfferInput) => void; kind: Kind; setKind: (kind: Kind) => void
}) {
  const [text, setText] = useState('')
  return (
    <Card className="offer-form">
      <div className="tabs" role="tablist" aria-label="Format de l’offre">
        {(['texte', 'pdf', 'image', 'document'] as const).map((k) => (
          <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'active' : ''} onClick={() => setKind(k)} type="button">
            {k === 'texte' ? 'Coller le texte' : k === 'pdf' ? 'PDF d’une offre' : k === 'image' ? 'Capture (LinkedIn…)' : 'Catalogue / sujets (PDF)'}
          </button>
        ))}
      </div>
      {kind === 'document' ? (
        <p className="small muted">
          Déposez ci-dessous le PDF d’un sujet ou le catalogue de sujets d’une entreprise : chaque sujet est repéré et comparé à votre CV.
        </p>
      ) : kind === 'texte' ? (
        <form onSubmit={(event) => { event.preventDefault(); onSubmit({ kind: 'texte', text }) }}>
          <label htmlFor="offer-text" className="sr-only">Texte de l’offre</label>
          <textarea
            id="offer-text"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Collez ici l’offre de stage ou d’emploi : missions, profil recherché, compétences…"
            rows={9}
            maxLength={20000}
            disabled={busy}
          />
          <div className="form-foot">
            <span className="muted small">{text.length} / 20 000 caractères</span>
            <button className="btn primary" type="submit" disabled={busy || text.trim().length < 50}>Analyser l’offre</button>
          </div>
        </form>
      ) : (
        <Dropzone
          accept={kind === 'pdf' ? 'application/pdf,.pdf' : 'image/png,image/jpeg,image/webp'}
          hint={kind === 'pdf' ? 'PDF de l’offre, 10 Mo maximum.' : 'Capture nette en PNG, JPEG ou WebP. Lecture OCR locale.'}
          disabled={busy}
          onFile={(file) => onSubmit({ kind: kind === 'image' ? 'image' : 'pdf', file })}
        />
      )}
    </Card>
  )
}

function SkillTable({ title, lines }: { title: string; lines?: SkillLine[] }) {
  if (!lines?.length) return null
  return (
    <div className="skill-table">
      <h4 className="sub">{title}</h4>
      <ul>
        {lines.map((line) => (
          <li key={line.skill} className={line.assessed === false ? 'unassessed' : undefined}>
            <span className="skill-name">{line.skill}</span>
            {line.kind === 'domain' && <span className="tag">domaine</span>}
            {line.assessed === false ? (
              <span className="pill" title="Ni technologie ni domaine connus : affiché, hors du score">
                non évalué{line.evidence?.length ? ' · trouvé dans le CV' : ''}
              </span>
            ) : (
              <span className={`pill ${STATUS_TONE[line.status] || ''}`}>{line.status}</span>
            )}
            {(line.via?.length || line.evidence?.length) ? (
              <span className="muted small">
                {line.via?.length ? `via ${line.via.join(', ')} · ` : ''}{line.evidence?.[0] ?? ''}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  )
}

const STRENGTH_FR: Record<string, string> = { mandatory: 'obligatoire', optional: 'souhaitée', mentioned: 'citée' }
const GAP_STATUS: Record<string, string> = {
  adaptable: 'adaptable', transferable: 'outil proche connu', missing: 'à apprendre',
}

/** Unproven tools of the offer: what the candidate builds on, and a concrete plan. */
function AdaptationCard({ plan }: { plan: Adaptation }) {
  return (
    <Card title="Capacité d’adaptation et plan d’action" className="adaptation">
      <div className="adapt-head">
        {plan.score != null && <ScoreRing value={plan.score} label="Adaptation" size={112} />}
        <p className="small">
          {plan.adaptable} technologie{plan.adaptable > 1 ? 's' : ''} sur {plan.gaps} non prouvée{plan.gaps > 1 ? 's' : ''} par
          le CV {plan.adaptable > 1 ? 'reposent' : 'repose'} sur un domaine que vous avez pratiqué. Ce score mesure la
          proximité avec votre pratique, pas une maîtrise ni une probabilité d’embauche : seul un projet réalisé la prouve.
        </p>
      </div>
      <ul className="adapt-list">
        {plan.tips.map((tip) => (
          <li key={tip.skill}>
            <div className="sem-head">
              <strong>{tip.skill}</strong>
              <span className="tag">{STRENGTH_FR[tip.strength]}</span>
              <span className={`pill ${tip.status === 'missing' ? 'low' : 'mid'}`}>{GAP_STATUS[tip.status] ?? tip.status}</span>
              {tip.base.length > 0 && <span className="muted small">base : {tip.base.join(', ')}{tip.domain ? ` (${tip.domain})` : ''}</span>}
            </div>
            <ol className="numbered small">{tip.actions.map((a) => <li key={a}>{a}</li>)}</ol>
          </li>
        ))}
      </ul>
    </Card>
  )
}

/** Concrete actions, each tied to a computed fact (no generic advice). */
function recommendations(analysis: Analysis): string[] {
  const tips: string[] = []
  const match = analysis.match
  if (match?.review?.advice) tips.push(...match.review.advice)
  for (const tip of (match?.adaptation?.tips ?? []).filter((t) => t.strength === 'mandatory').slice(0, 2)) {
    tips.push(tip.actions[0])
  }
  if (match) {
    for (const wording of match.senior.wording) {
      tips.push(`Reprenez le terme exact de l’offre : vous écrivez ${wording}. Un ATS littéral peut ne pas faire le lien.`)
    }
    const relevant = match.senior.entries.filter((e) => e.requirements.length)
    for (const entry of relevant) {
      const missing = [
        !entry.contribution && 'votre rôle personnel (« j’ai conçu… »)',
        !entry.metrics.length && 'un résultat chiffré',
        !entry.depth.length && 'le déploiement, les tests ou l’évaluation',
      ].filter(Boolean)
      if (missing.length) tips.push(`« ${entry.label} » prouve ${entry.requirements.join(', ')} : précisez ${missing.join(', ')}.`)
    }
    if (match.senior.unused_skills.length) {
      tips.push(`Montrez dans un projet ou une expérience : ${match.senior.unused_skills.slice(0, 5).join(', ')} (déclarées seulement).`)
    }
    if (!match.senior.links.includes('GitHub')) tips.push('Ajoutez un lien GitHub ou une démo pour rendre vos projets vérifiables.')
  }
  if (analysis.ats) tips.push(...analysis.ats.recommendations)
  return [...new Set(tips)]
}

function Results({ analysis }: { analysis: Analysis }) {
  const { offer, ats, match } = analysis
  const position = offer.position
  const eligibility = ELIGIBILITY[ats?.eligibility.status ?? match?.ats.eligibility ?? ''] ?? null
  const keywords = ats?.keywords ?? []
  const tips = recommendations(analysis)
  return (
    <div className="results">
      <section className="result-head card">
        <div>
          <span className="eyebrow">Offre analysée</span>
          <h2>{position?.title || match?.offer || 'Offre'}</h2>
          <p className="muted">{[position?.company, position?.location, position?.contract_type].filter(Boolean).join(' · ')}</p>
          {eligibility && <span className={`badge ${eligibility.tone}`}>{eligibility.label}</span>}
          {ats && <p className="small reason">{ats.eligibility.reason}</p>}
        </div>
        <div className="rings">
          {match && match.assessable !== false && <ScoreRing value={match.score} label="Correspondance" />}
          {match && match.assessable === false && (
            <span className="badge mid" title="L’offre ne nomme aucune technologie ni aucun domaine">Correspondance non évaluable</span>
          )}
          {ats?.scores.normalized_match != null && <ScoreRing value={ats.scores.normalized_match} label="Mots-clés ATS" size={112} />}
          {ats && <ScoreRing value={ats.scores.readability} label="Lisibilité" size={112} />}
        </div>
      </section>
      <p className="disclaimer">
        Le score de correspondance mesure l’adéquation de votre CV aux exigences écrites de l’offre.
        Ce n’est pas une probabilité d’être recruté : il augmente quand votre CV prouve mieux ce que l’offre demande.
      </p>
      {analysis.matchError && <p className="warning">Comparaison détaillée indisponible : {analysis.matchError}</p>}
      {[...(offer.warnings ?? []), ...(match?.warnings ?? [])].map((w) => <p key={w} className="warning">{w}</p>)}

      <div className="grid two">
        <Card title="Ce que demande l’offre">
          <h4 className="sub">Compétences obligatoires</h4><Chips items={offer.mandatory_skills} tone="strong" />
          <h4 className="sub">Souhaitées</h4><Chips items={offer.preferred_skills} />
          <h4 className="sub">Technologies du projet</h4><Chips items={offer.project_technologies} tone="soft" />
          {offer.education_requirements.length > 0 && <><h4 className="sub">Formation</h4><Chips items={offer.education_requirements} /></>}
          {offer.constraints.length > 0 && <><h4 className="sub">Contraintes à confirmer</h4><Chips items={offer.constraints} tone="soft" /></>}
          {offer.responsibilities.length > 0 && (
            <>
              <h4 className="sub">Missions du stage (information, non notées)</h4>
              <ul className="missions">{offer.responsibilities.map((m) => <li key={m}>{m}</li>)}</ul>
            </>
          )}
        </Card>
        {ats && (
          <Card title="Critères d’éligibilité">
            <ul className="criteria">
              {ats.eligibility.criteria.filter((c) => c.status !== 'non_applicable').map((c) => (
                <li key={c.criterion} className={c.status}>
                  <strong>{CRITERION[c.criterion] ?? c.criterion}</strong>
                  {c.blocking && <span className="tag">bloquant</span>}
                  <p className="small">{c.message}</p>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
      <JudgeCard judge={offer.skill_judge} source="offre" />

      {match && (
        <Card title={`État de votre CV face à l’offre · ${VERDICT[match.verdict]}`}>
          <p className="muted small">
            {`Score = 72 % technologies (${match.requirement_score}) + 28 % domaines (${match.domain_alignment})`}
            {match.bonus_points ? ` + bonus ${match.bonus_points} (${(match.bonus_terms ?? []).join(', ')})` : ''}
            {match.main_domain ? ` · domaine principal : ${match.main_domain} (ses exigences comptent ×1,5)` : ''}
          </p>
          {match.generic_terms?.length ? (
            <p className="muted small">Termes génériques ignorés (ni technologie ni domaine) : {match.generic_terms.join(', ')}</p>
          ) : null}
          <div className="grid two">
            <SkillTable title={`Obligatoires (${match.mandatory.covered}/${match.mandatory.total})`} lines={match.skills.mandatory} />
            <SkillTable title={`Souhaitées (${match.optional.covered}/${match.optional.total})`} lines={match.skills.optional} />
          </div>
          {match.skills.mentioned?.length ? (
            <SkillTable title="Citées dans le projet (poids 0,5)" lines={match.skills.mentioned} />
          ) : null}
        </Card>
      )}


      {match?.adaptation && match.adaptation.tips.length > 0 && <AdaptationCard plan={match.adaptation} />}

      <SemanticCard report={analysis.semantic} error={analysis.semanticError} />

      {keywords.length > 0 && (
        <Card title="Mots-clés vus par un ATS">
          <div className="grid three">
            <div><h4 className="sub">Écrits comme dans l’offre</h4><Chips items={keywords.filter((k) => k.status === 'trouve_litteral').map(keywordLabel)} tone="good" /></div>
            <div><h4 className="sub">Écrits autrement</h4><Chips items={keywords.filter((k) => k.status === 'trouve_normalise').map((k) => `${keywordLabel(k)} ← ${k.normalized_match.cv_form ?? ''}`)} tone="mid" /></div>
            <div><h4 className="sub">Non trouvés</h4><Chips items={keywords.filter((k) => k.status === 'non_trouve').map(keywordLabel)} tone="low" /></div>
          </div>
        </Card>
      )}

      {match?.review && (
        <Card title="Avis du recruteur senior" className="review">
          <p className="lead small">{match.review.summary}</p>
          <div className="grid two">
            <div><h4 className="sub">Points forts</h4><ul className="bullets good">{(match.review.strengths ?? []).map((s) => <li key={s}>{s}</li>)}</ul></div>
            <div><h4 className="sub">Lacunes</h4><ul className="bullets low">{(match.review.gaps ?? []).map((s) => <li key={s}>{s}</li>)}</ul></div>
          </div>
          {match.review.interview_questions?.length ? (
            <><h4 className="sub">Questions d’entretien probables</h4><ul className="bullets">{match.review.interview_questions.map((q) => <li key={q}>{q}</li>)}</ul></>
          ) : null}
        </Card>
      )}

      {tips.length > 0 && (
        <Card title="Recommandations pour augmenter votre score" className="tips">
          <ol className="numbered">{tips.map((t) => <li key={t}>{t}</li>)}</ol>
        </Card>
      )}
      {ats && <Corrections ats={ats} />}
      {match && <CvTex key={match.match_id} matchId={match.match_id} />}
    </div>
  )
}

export default function OfferMatch({ hasCv, busy, error, analysis, onSubmit, subjects, applied, onSubject, onBack }: Props) {
  const [kind, setKind] = useState<Kind>('texte')
  if (!hasCv) {
    return (
      <div className="empty">
        <h1>Commencez par votre CV</h1>
        <p>La comparaison avec une offre utilise le CV déjà analysé.</p>
        <a className="btn primary" href="#accueil">Déposer mon CV</a>
      </div>
    )
  }
  return (
    <div className="page">
      <header className="page-head">
        <span className="eyebrow">CV × Offre</span>
        <h1>Comparez votre CV à une offre</h1>
        <p className="lead">Collez l’offre, déposez son PDF ou une capture d’écran : vous obtenez l’état de votre CV, les corrections et les actions prioritaires.</p>
      </header>
      <OfferForm busy={busy} onSubmit={onSubmit} kind={kind} setKind={setKind} />
      {kind === 'document' && !analysis && <SubjectDocuments subjects={subjects} applied={applied} busy={busy} onDetails={onSubject} />}
      {kind === 'document' && analysis && !busy && (
        <button type="button" className="btn ghost" onClick={onBack}>← Revenir aux sujets du document</button>
      )}
      {busy && <Loader steps={['Lecture de l’offre et de ses exigences (capture : modèle de vision local, jusqu’à 3–4 minutes)', 'Filtre ATS : mots-clés et critères', 'Avis du recruteur senior (modèle local, ~20 s)', 'Matching sémantique : ESCO, BM25 + embeddings, reranking']} />}
      <ErrorBox message={error} />
      {analysis && !busy && <Results analysis={analysis} />}
    </div>
  )
}

/** A term the ATS searches but does not count (outside the taxonomy, soft skill), as in the match score. */
function keywordLabel(k: KeywordResult): string {
  return k.scored === false ? `${k.term} (non compté)` : k.term
}
