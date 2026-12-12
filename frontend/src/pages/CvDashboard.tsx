import { useState } from 'react'
import { JudgeCard } from '../components/JudgeCard'
import { CvSearch } from '../components/Semantic'
import { Card, Chips, ScoreRing } from '../components/ui'
import type { AtsReport, CvResult, CvSection, Item } from '../types'

const LABELS: Record<string, string> = {
  summary: 'Profil', profile: 'Profil', education: 'Formation', experience: 'Expérience',
  projects: 'Projets', skills: 'Compétences', languages: 'Langues',
  certifications: 'Certifications', associations: 'Vie associative', awards: 'Distinctions',
  interests: 'Centres d’intérêt',
}
// What a recruiter expects on a student CV (MATCHING_SPEC §3.2).
const EXPECTED = ['education', 'experience', 'projects', 'skills', 'languages']

function sectionLabel(section: CvSection): string {
  return section.title || LABELS[section.type] || section.type
}

function Entry({ item }: { item: Item }) {
  return (
    <li className="entry">
      <div className="entry-head">
        <strong>{item.title || item.organization || 'Sans titre'}</strong>
        {item.dates && <span className="date">{item.dates.text}</span>}
      </div>
      {item.organization && item.title && (
        <p className="org">{item.organization}{item.location ? ` · ${item.location}` : ''}</p>
      )}
      {item.description && <ul className="bullets">{item.description.map((d) => <li key={d}>{d}</li>)}</ul>}
      {item.technologies && <Chips items={item.technologies} tone="soft" />}
    </li>
  )
}

function SectionBody({ section }: { section: CvSection }) {
  return (
    <>
      {section.items && <ul className="entries">{section.items.map((i) => <Entry key={i.ref} item={i} />)}</ul>}
      {section.subsections?.map((group) => (
        <div key={group.title}>
          <h4 className="sub">{group.title}</h4>
          <ul className="entries">{group.items.map((i) => <Entry key={i.ref} item={i} />)}</ul>
        </div>
      ))}
      {section.skills && Object.entries(section.skills).map(([category, names]) => (
        <div key={category} className="skill-group">
          <h4 className="sub">{category}</h4>
          <Chips items={names} />
        </div>
      ))}
      {section.languages && (
        <ul className="chips">
          {section.languages.map((l) => (
            <li key={l.ref} className="chip">{l.name}{l.level || l.cefr ? ` · ${l.level || l.cefr}` : ''}</li>
          ))}
        </ul>
      )}
      {section.certifications && (
        <ul className="bullets">
          {section.certifications.map((c) => (
            <li key={c.ref}>{c.name}{c.issuer ? ` — ${c.issuer}` : ''}{c.date ? ` (${c.date.text})` : ''}</li>
          ))}
        </ul>
      )}
      {section.text && section.text.map((line) => <p key={line}>{line}</p>)}
    </>
  )
}

export function Corrections({ ats }: { ats: AtsReport }) {
  const total = ats.language_issues.length + ats.technology_spelling.length
  return (
    <Card title={`Corrections (${total})`}>
      {total === 0 && <p className="ok-text">Aucune faute détectée par le correcteur.</p>}
      <ul className="fixes">
        {ats.language_issues.map((issue) => (
          <li key={`${issue.line_id}-${issue.word}`}>
            <span className="wrong">{issue.word}</span> → <span className="right">{issue.suggestion}</span>
            <span className="tag">{issue.kind}</span>
            <p className="muted small">« {issue.context} »</p>
          </li>
        ))}
        {ats.technology_spelling.map((issue) => (
          <li key={`${issue.line_id}-${issue.found}`}>
            <span className="wrong">{issue.found}</span> → <span className="right">{issue.correct}</span>
            <span className="tag">technologie</span>
            <p className="muted small">« {issue.context} »</p>
          </li>
        ))}
      </ul>
    </Card>
  )
}

interface Props {
  cv: CvResult | null
  ats: AtsReport | null
  restoring: boolean
  onDelete: () => Promise<void>
}

function DeleteCv({ id, kept, onDelete }: { id: string; kept: boolean; onDelete: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function remove() {
    if (!window.confirm('Supprimer votre CV ? Son analyse sera effacée de votre compte.')) return
    setBusy(true)
    setError(null)
    try { await onDelete() } catch (e) { setError(e instanceof Error ? e.message : 'Suppression impossible.') } finally { setBusy(false) }
  }
  return (
    <div className="cv-storage">
      <p className="small muted">
        {kept
          ? 'CV enregistré dans votre compte jusqu’à ce que vous le remplaciez ou le supprimiez.'
          : 'Base locale indisponible : ce CV est gardé en mémoire 30 minutes seulement.'}
      </p>
      {kept && (
        <p className="small muted">
          Identifiant du CV (facultatif pour MCP, CAREERMATCH_CV_ID) : <code>{id}</code>
        </p>
      )}
      <button type="button" className="btn ghost small" onClick={() => void remove()} disabled={busy}>
        {busy ? 'Suppression…' : 'Supprimer mon CV'}
      </button>
      {error && <p className="error small" role="alert">{error}</p>}
    </div>
  )
}

export default function CvDashboard({ cv, ats, restoring, onDelete }: Props) {
  if (!cv && restoring) {
    return (
      <div className="empty">
        <span className="spinner" aria-hidden="true" />
        <p role="status">Ouverture de votre CV enregistré…</p>
      </div>
    )
  }
  if (!cv) {
    return (
      <div className="empty">
        <h1>Aucun CV analysé</h1>
        <p>Déposez votre CV sur la page d’accueil pour voir votre tableau de bord.</p>
        <a className="btn primary" href="#accueil">Déposer mon CV</a>
      </div>
    )
  }
  const person = cv.candidate
  const present = new Set(cv.sections.map((s) => s.type))
  const contacts = [
    person.email && { label: person.email, href: `mailto:${person.email}` },
    person.phone && { label: person.phone },
    person.linkedin && { label: 'LinkedIn', href: person.linkedin.startsWith('http') ? person.linkedin : `https://${person.linkedin}` },
    person.github && { label: 'GitHub', href: person.github.startsWith('http') ? person.github : `https://${person.github}` },
    person.portfolio && { label: 'Portfolio', href: person.portfolio.startsWith('http') ? person.portfolio : `https://${person.portfolio}` },
  ].filter(Boolean) as { label: string; href?: string }[]

  return (
    <div className="dashboard">
      <aside className="side">
        <Card className="profile">
          <div className="avatar" aria-hidden="true">
            {(person.full_name || 'CV').split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase()}
          </div>
          <h1>{person.full_name || 'Candidat'}</h1>
          {(person.headline || person.target_role) && <p className="headline">{person.headline || person.target_role}</p>}
          {person.location && <p className="muted">{person.location}</p>}
          <ul className="contacts">
            {contacts.map((c) => (
              <li key={c.label}>{c.href ? <a href={c.href} target="_blank" rel="noreferrer noopener">{c.label}</a> : c.label}</li>
            ))}
          </ul>
          <DeleteCv id={cv.document_id} kept={cv.kept === true} onDelete={onDelete} />
        </Card>
        {ats && (
          <Card title="Lisibilité">
            <ScoreRing value={ats.scores.readability} label="sur 100" />
            <ul className="checks">
              {ats.parsing.map((check) => (
                <li key={check.id} className={check.status} title={check.message}>{check.message}</li>
              ))}
            </ul>
          </Card>
        )}
        <Card title="Sections attendues">
          <ul className="checklist">
            {EXPECTED.map((type) => (
              <li key={type} className={present.has(type) ? 'yes' : 'no'}>
                {LABELS[type]} {present.has(type) ? '✓' : '— absente'}
              </li>
            ))}
          </ul>
        </Card>
        <JudgeCard judge={cv.skill_judge} source="CV" />
        <a className="btn primary block" href="#offre">Comparer à une offre →</a>
      </aside>

      <div className="main-col">
        {cv.status !== 'completed' && (
          <p className="warning">Extraction incomplète ({cv.status}) : certaines sections peuvent manquer.</p>
        )}
        {person.presentation && <Card title="Présentation"><p>{person.presentation}</p></Card>}
        <nav className="section-tabs" aria-label="Sections du CV">
          {cv.sections.map((s) => <a key={s.ref} href={`#cv`} onClick={(event) => {
            event.preventDefault()
            document.getElementById(`sec-${s.ref}`)?.scrollIntoView({ behavior: 'smooth' })
          }}>{sectionLabel(s)}</a>)}
        </nav>
        {cv.sections.map((section) => (
          <div id={`sec-${section.ref}`} key={section.ref}>
            <Card title={sectionLabel(section)}><SectionBody section={section} /></Card>
          </div>
        ))}
        <CvSearch cvId={cv.document_id} />
        {ats && <Corrections ats={ats} />}
        {ats && ats.recommendations.length > 0 && (
          <Card title="Conseils pour votre CV">
            <ul className="bullets">{ats.recommendations.map((r) => <li key={r}>{r}</li>)}</ul>
          </Card>
        )}
      </div>
    </div>
  )
}
