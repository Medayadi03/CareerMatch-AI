import { useState } from 'react'
import type { Subject, SubjectDocument, SubjectHeading } from '../types'
import type { AppliedState } from '../useApplied'
import { PARTIAL, scoreOf, subjectKey, type SubjectsState } from '../useSubjects'
import SheetView from './SheetView'
import { Card, Dropzone, ErrorBox, ScoreRing } from './ui'

const KIND: Record<SubjectDocument['kind'], string> = {
  catalogue: 'Catalogue de sujets', sujet: 'Sujet', autre: 'Aucun sujet repéré',
}
const VERDICT: Record<string, string> = {
  fort: 'Très bon alignement', bon: 'Bon alignement', partiel: 'Alignement partiel',
  faible: 'Alignement faible', non_evaluable: 'Non évaluable',
}
const METHOD: Record<NonNullable<SubjectDocument['method']>, string> = {
  template: 'modèle de fiche répété (une fiche par sujet, rubriques identiques)',
  labels: 'libellés « Sujet n » du document',
  contents: 'liste des sujets du document (sommaire), retrouvés plus loin avec leur présentation',
  repeated_sections: 'rubriques répétées d’un sujet à l’autre (Description, Compétences…)',
  pages: 'un sujet par page (titre en haut de page, suite sur les pages suivantes)',
  title_size: 'taille des titres',
  local_model: 'modèle local, qui a désigné les lignes de titre (vérifiées par le code)',
  whole_document: 'le document entier forme un seul sujet',
  none: 'aucun sujet repéré',
}
const WARNING: Record<string, string> = {
  subjects_cut_by_title_size: 'Aucun libellé « Sujet n » : les sujets ont été découpés d’après la taille des titres.',
  subjects_cut_by_contents: 'Aucun libellé « Sujet n » : sujets retrouvés grâce à la liste (sommaire) du document.',
  subjects_cut_by_pages: 'Aucun libellé « Sujet n » : un sujet par page, d’après le titre en haut de chaque page.',
  subjects_cut_by_repeated_sections: 'Aucun libellé « Sujet n » : sujets découpés d’après les rubriques qui se répètent.',
  subject_mentioned_more_than_once: 'Certains sujets sont cités plusieurs fois (sommaire, page d’accueil) : chacun n’est montré qu’une fois, avec sa présentation la plus complète.',
  subject_continued_on_next_page: 'Un titre répété en haut de la page suivante a été lu comme la suite du même sujet.',
  same_title_different_subjects: 'Deux sujets portent le même titre avec des présentations différentes : ils restent séparés (voir leurs pages).',
  subjects_cut_by_local_model: 'Découpage proposé par le modèle local (lignes de titre désignées puis vérifiées) : vérifiez sur le PDF.',
  subjects_cut_by_template: 'Une fiche par sujet : le document répète le même modèle (rubriques identiques) ; titre et domaine lus sur chaque fiche.',
  whole_document_is_one_subject: 'Le document entier est lu comme un seul sujet.',
  too_many_subjects: 'Plus de 150 sujets : seuls les 150 premiers sont gardés.',
  subject_text_truncated: 'Un sujet très long a été tronqué à 20 000 caractères.',
  outline_truncated: 'Plan limité aux 600 premiers titres.',
}

interface Props {
  subjects: SubjectsState
  applied: AppliedState
  busy: boolean
  onDetails: (documentId: string, index: number) => void
}

function ScanNote({ ocr }: { ocr: NonNullable<SubjectDocument['ocr']> }) {
  const pages = ocr.pages.length
  return (
    <details className="note">
      <summary>
        {pages} page{pages > 1 ? 's' : ''} scannée{pages > 1 ? 's' : ''} lue{pages > 1 ? 's' : ''} par OCR
        {ocr.mean_confidence != null && ` · confiance moyenne ${Math.round(ocr.mean_confidence)} %`}
        {ocr.failed.length > 0 && ` · ${ocr.failed.length} page${ocr.failed.length > 1 ? 's' : ''} illisible${ocr.failed.length > 1 ? 's' : ''}`}
      </summary>
      <p className="small muted">
        Texte reconnu sur l’image : des erreurs de lecture restent possibles, vérifiez la page indiquée sur chaque sujet.
        {ocr.low_confidence_lines > 0 && ` ${ocr.low_confidence_lines} ligne${ocr.low_confidence_lines > 1 ? 's' : ''} à faible confiance.`}
        {ocr.failed.length > 0 && ` Pages non lues : ${ocr.failed.join(', ')}.`}
        {' '}Lecture en {(ocr.elapsed_ms / 1000).toFixed(1)} s.
      </p>
      {ocr.corrections.length > 0 && (
        <p className="small muted">Corrections automatiques (noms d’outils connus seulement) : {ocr.corrections.join(' · ')}</p>
      )}
    </details>
  )
}

const ROLE: Record<SubjectHeading['role'], string> = { sujet: 'sujet', domaine: 'domaine', rubrique: 'rubrique', titre: '' }

/** The document as it presents itself: each title as written, then the first words under it. */
function Structure({ document }: { document: SubjectDocument }) {
  const titles = document.outline.filter((h) => h.role !== 'rubrique')
  if (titles.length === 0) return null
  const domains = titles.filter((h) => h.role === 'domaine').length
  return (
    <details className="outline" open={titles.length <= 40}>
      <summary>
        Structure du document : {titles.length} titre{titles.length > 1 ? 's' : ''}
        {domains > 0 && `, ${domains} domaine${domains > 1 ? 's' : ''}`}
      </summary>
      {document.method && <p className="small muted">Découpage des sujets : {METHOD[document.method]}.</p>}
      <ol>
        {titles.map((h, i) => (
          <li key={`${h.page}-${i}`} className={`level-${h.level} role-${h.role}`}>
            <span className="heading">
              {ROLE[h.role] && <span className="tag">{ROLE[h.role]}</span>} {h.text} <span className="muted small">p. {h.page}</span>
            </span>
            {h.excerpt && <span className="excerpt">{h.excerpt}</span>}
          </li>
        ))}
      </ol>
      <p className="small muted">Titres et extraits recopiés du PDF, sans reformulation.</p>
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
            <span className="source-mark">
              {subject.last_page > subject.page ? `Pages ${subject.page}-${subject.last_page}` : `Page ${subject.page}`}
            </span>
            {subject.section && <><strong>{subject.section}</strong> · </>}
            {subject.domains.length > 0 ? subject.domains.join(' · ') : 'Domaine non reconnu'}
          </p>
          {subject.summary && <p className="subject-summary small">{subject.summary}</p>}
          {subject.mentions.length > 0 && (
            <p className="muted small">Aussi cité p. {subject.mentions.join(', ')} (montré une seule fois)</p>
          )}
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
          {analysis.sheet && <SheetView sheet={analysis.sheet} />}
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
          <p className="note" role="status"><span className="spinner small" aria-hidden="true" /> Lecture du document : plan, sujets, domaines… Un PDF scanné passe par l’OCR (environ 0,2 s par page, plus pour un gros catalogue).</p>
        ) : (
          <Dropzone accept="application/pdf,.pdf" hint="PDF texte ou scanné (OCR local), 50 Mo et 120 pages au plus." disabled={reading} onFile={(file) => void subjects.read(file)} />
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
          {current.reused && <p className="note" role="status">Document déjà lu : lecture et pourcentages repris, sans nouvelle analyse.</p>}
          {current.ocr && <ScanNote ocr={current.ocr} />}
          {current.warnings.map((w) => <p key={w} className="warning">{WARNING[w] ?? w}</p>)}
          <Structure document={current} />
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
