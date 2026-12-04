import { useState } from 'react'
import type { OfferInput } from '../api'
import { Card, Chips, Dropzone, ErrorBox, Loader, ScoreRing } from '../components/ui'
import type { AtsReport, MatchResult, OfferResult, SkillLine } from '../types'
import { Corrections } from './CvDashboard'

export interface Analysis {
  offer: OfferResult
  ats: AtsReport | null
  match: MatchResult | null
  matchError: string | null
}

interface Props {
  hasCv: boolean
  busy: boolean
  error: string | null
  analysis: Analysis | null
  onSubmit: (input: OfferInput) => void
}

const ELIGIBILITY: Record<string, { label: string; tone: string }> = {
  eligible: { label: 'Éligible', tone: 'good' },
  a_verifier: { label: 'À vérifier', tone: 'mid' },
  non_eligible: { label: 'Critère bloquant non satisfait', tone: 'low' },
  offre_insuffisante: { label: 'Offre sans exigence exploitable', tone: 'mid' },
  cv_seul: { label: 'CV seul', tone: 'mid' },
}
const VERDICT: Record<string, string> = { fort: 'Très bon alignement', bon: 'Bon alignement', partiel: 'Alignement partiel', faible: 'Alignement faible' }
const CRITERION: Record<string, string> = {
  education_level: 'Niveau d’études', experience: 'Expérience', languages: 'Langues',
  mandatory_skills: 'Compétences obligatoires', constraints: 'Contraintes',
}
const STATUS_TONE: Record<string, string> = {
  'pratiqué': 'good', 'pratiqué via le domaine': 'good', 'déclaré': 'mid',
  'outil proche': 'mid', 'en apprentissage': 'mid', 'absent': 'low',
}

function OfferForm({ busy, onSubmit }: { busy: boolean; onSubmit: (input: OfferInput) => void }) {
  const [kind, setKind] = useState<OfferInput['kind']>('texte')
  const [text, setText] = useState('')
  return (
    <Card className="offer-form">
      <div className="tabs" role="tablist" aria-label="Format de l’offre">
        {(['texte', 'pdf', 'image'] as const).map((k) => (
          <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'active' : ''} onClick={() => setKind(k)} type="button">
            {k === 'texte' ? 'Coller le texte' : k === 'pdf' ? 'PDF' : 'Capture (LinkedIn…)'}
          </button>
        ))}
      </div>
      {kind === 'texte' ? (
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
          onFile={(file) => onSubmit({ kind, file })}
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
          <li key={line.skill}>
            <span className="skill-name">{line.skill}</span>
            <span className={`pill ${STATUS_TONE[line.status] || ''}`}>{line.status}</span>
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

/** Concrete actions, each tied to a computed fact (no generic advice). */
function recommendations(analysis: Analysis): string[] {
  const tips: string[] = []
  const match = analysis.match
  if (match?.review?.advice) tips.push(...match.review.advice)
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
          {match && <ScoreRing value={match.score} label="Correspondance" />}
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
        <Card title="Ce que demande l’offre" icon="◈">
          <h4 className="sub">Compétences obligatoires</h4><Chips items={offer.mandatory_skills} tone="strong" />
          <h4 className="sub">Souhaitées</h4><Chips items={offer.preferred_skills} />
          <h4 className="sub">Technologies du projet</h4><Chips items={offer.project_technologies} tone="soft" />
          {offer.education_requirements.length > 0 && <><h4 className="sub">Formation</h4><Chips items={offer.education_requirements} /></>}
          {offer.constraints.length > 0 && <><h4 className="sub">Contraintes à confirmer</h4><Chips items={offer.constraints} tone="soft" /></>}
        </Card>
        {ats && (
          <Card title="Critères d’éligibilité" icon="⚑">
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

      {match && (
        <Card title={`État de votre CV face à l’offre · ${VERDICT[match.verdict]}`} icon="◎">
          <div className="grid two">
            <SkillTable title={`Obligatoires (${match.mandatory.covered}/${match.mandatory.total})`} lines={match.skills.mandatory} />
            <SkillTable title={`Souhaitées (${match.optional.covered}/${match.optional.total})`} lines={match.skills.optional} />
          </div>
        </Card>
      )}

      {keywords.length > 0 && (
        <Card title="Mots-clés vus par un ATS" icon="⌕">
          <div className="grid three">
            <div><h4 className="sub">Écrits comme dans l’offre</h4><Chips items={keywords.filter((k) => k.status === 'trouve_litteral').map((k) => k.term)} tone="good" /></div>
            <div><h4 className="sub">Écrits autrement</h4><Chips items={keywords.filter((k) => k.status === 'trouve_normalise').map((k) => `${k.term} ← ${k.normalized_match.cv_form ?? ''}`)} tone="mid" /></div>
            <div><h4 className="sub">Non trouvés</h4><Chips items={keywords.filter((k) => k.status === 'non_trouve').map((k) => k.term)} tone="low" /></div>
          </div>
        </Card>
      )}

      {match?.review && (
        <Card title="Avis du recruteur senior" icon="✦" className="review">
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
        <Card title="Recommandations pour augmenter votre score" icon="↗" className="tips">
          <ol className="numbered">{tips.map((t) => <li key={t}>{t}</li>)}</ol>
        </Card>
      )}
      {ats && <Corrections ats={ats} />}
    </div>
  )
}

export default function OfferMatch({ hasCv, busy, error, analysis, onSubmit }: Props) {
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
      <OfferForm busy={busy} onSubmit={onSubmit} />
      {busy && <Loader steps={['Lecture de l’offre et de ses exigences', 'Filtre ATS : mots-clés et critères', 'Avis du recruteur senior (modèle local, ~20 s)']} />}
      <ErrorBox message={error} />
      {analysis && !busy && <Results analysis={analysis} />}
    </div>
  )
}
