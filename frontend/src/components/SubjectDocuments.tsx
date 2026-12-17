import { useState } from 'react'
import type { Subject, SubjectDocument } from '../types'
import type { AppliedState } from '../useApplied'
import { PARTIAL, scoreOf, subjectKey, type SubjectsState } from '../useSubjects'
import { Card, Dropzone, ErrorBox, ScoreRing } from './ui'

const KIND: Record<SubjectDocument['kind'], string> = {
  catalogue: 'Catalogue de sujets', sujet: 'Sujet', autre: 'Aucun sujet repéré',
}
const VERDICT: Record<string, string> = {
  fort: 'Très bon alignement', bon: 'Bon alignement', partiel: 'Alignement partiel',
  faible: 'Alignement faible', non_evaluable: 'Non évaluable',
}
const WARNING: Record<string, string> = {
  subjects_cut_by_title_size: 'Aucun libellé « Sujet n » : les sujets ont été découpés d’après la taille des titres.',
  whole_document_is_one_subject: 'Le document entier est lu comme un seul sujet.',
  too_many_subjects: 'Plus de 80 sujets : seuls les 80 premiers sont gardés.',
  subject_text_truncated: 'Un sujet très long a été tronqué à 20 000 caractères.',
  outline_truncated: 'Plan limité aux 300 premiers titres.',
}

interface Props {
  subjects: SubjectsState
  applied: AppliedState
  busy: boolean
  onDetails: (documentId: string, index: number) => void
}

function Outline({ document }: { document: SubjectDocument }) {
  const titles = document.outline.filter((h) => h.role !== 'rubrique')
  if (titles.length === 0) return null
  return (
    <details className="outline">
      <summary>Plan du document ({titles.length} titres)</summary>
      <ol>
        {titles.map((h, i) => (
          <li key={`${h.page}-${i}`} className={`level-${h.level}`}>
            {h.role === 'sujet' && <span className="tag">sujet</span>} {h.text} <span className="muted small">p. {h.page}</span>
          </li>
        ))}
      </ol>
    </details>
  )
}

function SubjectCard({ document, subject, state, applied, busy, onAnalyse, onDetails }: {
  document: SubjectDocument; subject: Subject; state: 'analysing' | 'queued' | null; applied: AppliedState; busy: boolean
  onAnalyse: () => void; onDetails: () => void
}) {
  const [open, setOpen] = useState(false)
  const score = scoreOf(subject)
  const analysis = subject.analysis
  const key = subjectKey(document.id, subject.index)
  return (
    <li className={`job card ${state ?? (score != null ? 'scored' : 'listed')}`}>
      <div className="job-head no-logo">
        <div className="job-title">
          <h3>{subject.title}</h3>
          <p className="muted small">
            <span className="source-mark">Page {subject.page}</span>
            {subject.domains.length > 0 ? subject.domains.join(' · ') : 'Domaine non reconnu'}
          </p>
          {subject.technologies.length > 0 && <ul className="tags">{subject.technologies.map((t) => <li key={t}>{t}</li>)}</ul>}
        </div>
        <div className="job-score">
          {score != null && <ScoreRing value={score} label="correspondance CV" unit="%" size={78} />}
          {state === 'analysing' && <span className="pill live"><span className="spinner small" aria-hidden="true" /> analyse en cours</span>}
          {state === 'queued' && <span className="pill">en attente</span>}
          {!state && analysis && score == null && <span className="pill">{analysis.status === 'error' ? 'erreur' : 'non évaluable'}</span>}
        </div>
      </div>
      {analysis && analysis.status !== 'error' && (
        <div className="job-body">
          {analysis.verdict && <p className="small"><strong>{VERDICT[analysis.verdict]}</strong>{analysis.mandatory && ` · obligatoires couvertes : ${analysis.mandatory}`}</p>}
          {analysis.strengths.length > 0 && <ul className="chips">{analysis.strengths.map((s) => <li key={s} className="chip kept">{s}</li>)}</ul>}
          {analysis.gaps.length > 0 && <ul className="chips">{analysis.gaps.map((s) => <li key={s} className="chip missing">Manque : {s}</li>)}</ul>}
        </div>
      )}
      {!analysis && subject.cv_skills.length > 0 && (
        <p className="muted small">Vos compétences citées : {subject.cv_skills.slice(0, 6).join(', ')}</p>
      )}
      {open && <pre className="subject-text">{subject.text}</pre>}
      <div className="job-actions">
        {!analysis && !state && <button type="button" className="btn small" onClick={onAnalyse}>Calculer le pourcentage</button>}
        {analysis && analysis.status !== 'error' && (
          <button type="button" className="btn small" onClick={onDetails} disabled={busy}>Analyse complète</button>
        )}
        {analysis?.status === 'error' && <button type="button" className="btn small" onClick={onAnalyse}>Réessayer</button>}
        {applied.has(key) ? (
          <button type="button" className="btn ghost small" onClick={() => applied.unmark(key)}>Postulé ✓ (retirer)</button>
        ) : (
          <button type="button" className="btn small apply" onClick={() => applied.mark({
            key, source: 'document', url: null, title: subject.title, company: document.name, location: null, logo: null,
            score, verdict: analysis?.verdict ?? null,
          })}>J’ai postulé</button>
        )}
        <button type="button" className="btn ghost small" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? 'Masquer le sujet' : 'Lire le sujet'}
        </button>
      </div>
    </li>
  )
}

/** « Document PDF » on the « CV × Offre » page: a subject or a company's catalogue. */
export default function SubjectDocuments({ subjects, applied, busy, onDetails }: Props) {
  const { documents, current, reading, error, analysing, queue } = subjects
  const stateOf = (index: number) => {
    if (!current) return null
    if (analysing?.id === current.id && analysing.index === index) return 'analysing' as const
    return queue.some((t) => t.id === current.id && t.index === index) ? 'queued' as const : null
  }
  const all = current?.subjects ?? []
  const matching = all
    .filter((s) => (scoreOf(s) ?? -1) >= PARTIAL)
    .sort((a, b) => (scoreOf(b) ?? 0) - (scoreOf(a) ?? 0))
  const waiting = all.filter((s) => !s.analysis && stateOf(s.index))
  const others = all.filter((s) => !matching.includes(s) && !waiting.includes(s))
  const card = (s: Subject) => current && (
    <SubjectCard key={s.index} document={current} subject={s} state={stateOf(s.index)} applied={applied} busy={busy}
      onAnalyse={() => subjects.analyse(s.index)} onDetails={() => onDetails(current.id, s.index)} />
  )
  return (
    <section className="subject-documents">
      <Card title="Document de sujets (PDF)">
        <p className="small muted">
          Un sujet de PFE ou le catalogue de sujets d’une entreprise : le plan est lu, chaque sujet repéré avec son domaine,
          puis les sujets proches de votre CV reçoivent leur pourcentage (modèle local la première fois, ensuite gardé).
          Le PDF lui-même n’est pas conservé.
        </p>
        {reading ? (
          <p className="note" role="status"><span className="spinner small" aria-hidden="true" /> Lecture du document : plan, sujets, domaines…</p>
        ) : (
          <Dropzone accept="application/pdf,.pdf" hint="PDF texte, 10 Mo et 60 pages au plus." disabled={reading} onFile={(file) => void subjects.read(file)} />
        )}
        <ErrorBox message={error} />
        {documents.length > 0 && (
          <ul className="document-list">
            {documents.map((d) => (
              <li key={d.id} className={current?.id === d.id ? 'active' : ''}>
                <button type="button" className="link" onClick={() => void subjects.open(d.id)}>{d.name}</button>
                <span className="muted small">
                  {KIND[d.kind]} · {d.subjects} sujet{d.subjects > 1 ? 's' : ''} · {d.analysed} analysé{d.analysed > 1 ? 's' : ''}
                  {d.best != null && ` · meilleur ${d.best} %`}
                </span>
                <button type="button" className="btn ghost small" onClick={() => {
                  if (window.confirm(`Supprimer « ${d.name} » et ses sujets ?`)) void subjects.remove(d.id)
                }}>Supprimer</button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {current && (
        <>
          <header className="document-head">
            <h2>{current.name}</h2>
            <p className="muted">
              {KIND[current.kind]} · {current.pages} page{current.pages > 1 ? 's' : ''} · {all.length} sujet{all.length > 1 ? 's' : ''}
              {(analysing?.id === current.id || waiting.length > 0) && ` · analyse en cours (${waiting.length} restant${waiting.length > 1 ? 's' : ''})`}
            </p>
          </header>
          {current.warnings.map((w) => <p key={w} className="warning">{WARNING[w] ?? w}</p>)}
          <Outline document={current} />
          {current.kind === 'autre' && (
            <p className="note">Aucun sujet de stage repéré (ni « Sujet n », ni missions ou compétences demandées). Le plan reste consultable.</p>
          )}
          {matching.length > 0 && (
            <>
              <h3>Sujets qui correspondent à votre CV</h3>
              <ol className="jobs">{matching.map(card)}</ol>
            </>
          )}
          {waiting.length > 0 && (
            <>
              <h3>En cours d’analyse</h3>
              <ol className="jobs">{waiting.map(card)}</ol>
            </>
          )}
          {others.length > 0 && (
            <details className="other-subjects" open={matching.length === 0 && waiting.length === 0}>
              <summary>Autres sujets du document ({others.length}) : titre et domaine</summary>
              <ol className="jobs compact">{others.map(card)}</ol>
            </details>
          )}
          <ul className="muted small">{current.limits.map((l) => <li key={l}>{l}</li>)}</ul>
        </>
      )}
    </section>
  )
}
