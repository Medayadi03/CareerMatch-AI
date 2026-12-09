import { useEffect, useMemo, useState } from 'react'
import { ErrorBox, ScoreRing } from '../components/ui'
import type { SearchHit } from '../types'
import type { SearchRun, SearchState } from '../useInternshipSearch'

interface Props {
  cvId: string | null
  suggestions: string[]
  onAnalyse: (text: string) => void
  search: SearchState
}

type Status = 'scored' | 'unscored' | 'analysing' | 'queued' | 'listed'
type View = 'all' | 'scored' | 'good'

const VERDICT: Record<string, string> = {
  fort: 'Très bon alignement', bon: 'Bon alignement', partiel: 'Alignement partiel',
  faible: 'Alignement faible', non_evaluable: 'Non évaluable',
}

function status(hit: SearchHit, run: SearchRun, busy: boolean): Status {
  if (hit.analysis) return hit.analysis.assessable && hit.analysis.score != null ? 'scored' : 'unscored'
  if (!busy || !run.queued.includes(hit.offer.url)) return 'listed'
  const next = run.queued.find((url) => !run.analysed.includes(url))
  return next === hit.offer.url ? 'analysing' : 'queued'
}

// Same order as the agent's final ranking, applied live while offers are being analysed.
function ordered(run: SearchRun, busy: boolean): SearchHit[] {
  const weight: Record<Status, number> = { scored: 0, unscored: 1, analysing: 2, queued: 3, listed: 4 }
  return run.hits
    .map((hit, index) => ({ hit, index, state: status(hit, run, busy) }))
    .sort((a, b) => weight[a.state] - weight[b.state]
      || (b.hit.analysis?.score ?? -1) - (a.hit.analysis?.score ?? -1)
      || (a.state === 'queued' ? run.queued.indexOf(a.hit.offer.url) - run.queued.indexOf(b.hit.offer.url) : 0)
      || a.index - b.index)
    .map(({ hit }) => hit)
}

function ago(published: string | null): string | null {
  if (!published) return null
  const time = Date.parse(published)
  if (Number.isNaN(time)) return null
  const days = Math.floor((Date.now() - time) / 86_400_000)
  return days <= 0 ? 'aujourd’hui' : days === 1 ? 'hier' : `il y a ${days} j`
}

function initials(name: string): string {
  const words = name.replace(/[^\p{L}\p{N} ]/gu, ' ').split(/\s+/).filter(Boolean)
  return (words.length > 1 ? words[0][0] + words[1][0] : (words[0] ?? '?').slice(0, 2)).toUpperCase()
}

function hue(name: string): number {
  let hash = 0
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) % 360
  return hash
}

// The company's logo (from the offer's JobPosting data), or a monogram: never the source's.
function CompanyLogo({ name, src }: { name: string; src: string | null }) {
  const [failed, setFailed] = useState(false)
  if (src && !failed) {
    return (
      <img className="company-logo" src={src} alt={`Logo ${name}`} loading="lazy"
        referrerPolicy="no-referrer" onError={() => setFailed(true)} />
    )
  }
  return (
    <span className="company-logo monogram" aria-hidden="true" style={{ background: `hsl(${hue(name)} 55% 38%)` }}>
      {initials(name)}
    </span>
  )
}

function Coverage({ value }: { value: string }) {
  const [covered, total] = value.split('/').map(Number)
  const ratio = total > 0 ? Math.min(1, covered / total) : 0
  return (
    <div className="coverage" title="Compétences obligatoires de l’offre prouvées par votre CV">
      <span className="small">Obligatoires couvertes</span>
      <span className="coverage-bar"><span style={{ width: `${Math.round(ratio * 100)}%` }} /></span>
      <strong className="small">{value}</strong>
    </div>
  )
}

function HitCard({ hit, state, onAnalyse }: { hit: SearchHit; state: Status; onAnalyse: (text: string) => void }) {
  const { offer, analysis } = hit
  const company = offer.company ?? offer.title
  const when = ago(offer.published)
  return (
    <li className={`job card ${state}`}>
      <div className="job-head">
        <CompanyLogo name={company} src={offer.logo} />
        <div className="job-title">
          <h3><a href={offer.url} target="_blank" rel="noreferrer noopener">{offer.title}</a></h3>
          <p className="muted small">{[offer.company, offer.location, when].filter(Boolean).join(' · ')}</p>
          {offer.types.length > 0 && (
            <ul className="tags">{offer.types.map((t) => <li key={t}>{t}</li>)}</ul>
          )}
        </div>
        <div className="job-score">
          {state === 'scored' && analysis?.score != null && <ScoreRing value={analysis.score} label="score" size={84} />}
          {state === 'analysing' && <span className="pill live"><span className="spinner small" aria-hidden="true" /> analyse…</span>}
          {state === 'queued' && <span className="pill">en file</span>}
          {state === 'unscored' && <span className="pill">non évaluable</span>}
          {state === 'listed' && <span className="pill">non noté</span>}
        </div>
      </div>
      {analysis && analysis.status !== 'error' && (
        <div className="job-body">
          <p className="small"><strong>{analysis.verdict ? VERDICT[analysis.verdict] : ''}</strong></p>
          {analysis.mandatory && <Coverage value={analysis.mandatory} />}
          {analysis.strengths.length > 0 && (
            <ul className="chips">{analysis.strengths.map((s) => <li key={s} className="chip kept">✓ {s}</li>)}</ul>
          )}
          {analysis.gaps.length > 0 && (
            <ul className="chips">{analysis.gaps.map((s) => <li key={s} className="chip missing">✗ {s}</li>)}</ul>
          )}
        </div>
      )}
      {analysis?.error && <p className="muted small">Analyse indisponible ({analysis.error}).</p>}
      {state === 'analysing' && <div className="shimmer" aria-hidden="true" />}
      {!analysis && hit.cv_skills.length > 0 && (
        <p className="muted small">Vos compétences citées : {hit.cv_skills.slice(0, 6).join(', ')}</p>
      )}
      <div className="job-actions">
        <button type="button" className="btn" onClick={() => onAnalyse(offer.text)}>Analyser en détail</button>
        <a className="btn ghost" href={offer.url} target="_blank" rel="noreferrer noopener">Offre d’origine ↗</a>
      </div>
    </li>
  )
}

function Progress({ run, busy }: { run: SearchRun; busy: boolean }) {
  if (!busy) return null
  const total = run.queued.length
  const done = run.analysed.length
  const current = run.hits.find((h) => h.offer.url === run.queued.find((u) => !run.analysed.includes(u)))
  const label = run.found === null
    ? 'Lecture des offres publiées…'
    : total === 0 ? 'Classement…' : `Analyse ${Math.min(done + 1, total)} / ${total}${current ? ` — ${current.offer.title}` : ''}`
  return (
    <div className="search-progress" role="status" aria-live="polite">
      <div className="progress-line">
        <span className="spinner" aria-hidden="true" />
        <span>{label}</span>
      </div>
      <span className="progress-bar"><span style={{ width: `${total ? Math.round((done / total) * 100) : 5}%` }} /></span>
      <p className="muted small">Chaque offre passe par la même analyse que « CV × Offre » (LLM local, 10 à 30 s par offre). Les résultats s’affichent au fur et à mesure.</p>
    </div>
  )
}

function Stats({ run }: { run: SearchRun }) {
  const scored = run.hits.flatMap((h) => (h.analysis?.assessable && h.analysis.score != null ? [h.analysis.score] : []))
  const best = scored.length ? Math.max(...scored) : null
  const good = scored.filter((s) => s >= 45).length
  return (
    <div className="stats">
      <div><strong>{run.found ?? '…'}</strong><span>offres trouvées</span></div>
      <div><strong>{run.analysed.length}</strong><span>analysées</span></div>
      <div><strong>{best ?? '—'}</strong><span>meilleur score</span></div>
      <div><strong>{good}</strong><span>score ≥ 45</span></div>
    </div>
  )
}

export default function JobSearch({ cvId, suggestions, onAnalyse, search }: Props) {
  const { query, setQuery, where, setWhere, busy, run, start } = search
  const [view, setView] = useState<View>('all')
  const [type, setType] = useState<string | null>(null)

  // Spontaneous search: opening the page with an analysed CV and no result runs the agent
  // for the profile, without typing anything.
  useEffect(() => {
    if (cvId && !run && !busy) void start(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cvId])

  const hits = useMemo(() => (run ? ordered(run, busy) : []), [run, busy])
  const types = useMemo(() => [...new Set(hits.flatMap((h) => h.offer.types))].sort(), [hits])
  const visible = hits.filter((hit) => {
    const score = hit.analysis?.assessable ? hit.analysis.score : null
    if (view === 'scored' && score == null) return false
    if (view === 'good' && (score == null || score < 45)) return false
    return !type || hit.offer.types.includes(type)
  })

  return (
    <div className="page job-search">
      <header className="page-head">
        <span className="eyebrow">Agent de recherche de stage</span>
        <h1>{run?.mode === 'profile' ? 'Stages recommandés pour votre profil' : 'Trouvez le stage qui vous correspond'}</h1>
        <p className="lead">
          L’agent lit les offres publiées, les compare à votre CV comme la page « CV × Offre »
          et les classe. Cherchez une technologie ou un domaine, ou laissez-le proposer d’après votre profil.
        </p>
      </header>
      {!cvId && <p className="note">Déposez d’abord votre CV sur l’accueil : l’agent compare chaque offre à votre profil.</p>}

      <form className="search-bar" role="search" onSubmit={(event) => { event.preventDefault(); void start(query) }}>
        <label htmlFor="q" className="sr-only">Technologie ou domaine</label>
        <input id="q" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="ex. Python, data science, DevOps…" maxLength={80} disabled={busy} />
        <label htmlFor="where" className="sr-only">Lieu</label>
        <input id="where" className="where" value={where} onChange={(e) => setWhere(e.target.value)} placeholder="Lieu" maxLength={60} disabled={busy} />
        <button className="btn primary" type="submit" disabled={!cvId || query.trim().length < 2 || busy}>Rechercher</button>
      </form>
      <div className="suggest">
        <button type="button" className={`chip button profile ${run?.mode === 'profile' ? 'active' : ''}`} disabled={busy || !cvId} onClick={() => void start(null)}>
          ✨ Pour mon profil
        </button>
        {suggestions.map((s) => (
          <button key={s} type="button" className="chip button" disabled={busy || !cvId} onClick={() => void start(s)}>{s}</button>
        ))}
      </div>

      {run && (
        <>
          <p className="muted small run-label">
            {run.mode === 'profile'
              ? `Recherche spontanée · dernières offres publiées · ${run.location}`
              : `« ${run.query} » · ${run.location}`}
          </p>
          <Progress run={run} busy={busy} />
          <ErrorBox message={run.error} />
          {run.found !== null && <Stats run={run} />}
          {hits.length > 0 && (
            <div className="toolbar" role="toolbar" aria-label="Filtrer les offres">
              <div className="segmented">
                {([['all', 'Toutes'], ['scored', 'Notées'], ['good', 'Score ≥ 45']] as const).map(([key, label]) => (
                  <button key={key} type="button" className={view === key ? 'active' : ''} aria-pressed={view === key} onClick={() => setView(key)}>{label}</button>
                ))}
              </div>
              {types.length > 1 && (
                <div className="segmented">
                  <button type="button" className={type === null ? 'active' : ''} aria-pressed={type === null} onClick={() => setType(null)}>Tous types</button>
                  {types.map((t) => (
                    <button key={t} type="button" className={type === t ? 'active' : ''} aria-pressed={type === t} onClick={() => setType(t)}>{t}</button>
                  ))}
                </div>
              )}
            </div>
          )}
          {run.found === 0 && !busy && (
            <p className="note">Aucune offre trouvée. Essayez une recherche plus large, ou LinkedIn ci-dessous.</p>
          )}
          {visible.length > 0 && (
            <ol className="jobs">
              {visible.map((hit) => (
                <HitCard key={hit.offer.url} hit={hit} state={status(hit, run, busy)} onAnalyse={onAnalyse} />
              ))}
            </ol>
          )}
          {hits.length > 0 && visible.length === 0 && <p className="note">Aucune offre pour ce filtre.</p>}
          {run.result && (
            <section className="card linkedin-card">
              <h3><span aria-hidden="true">in</span> Continuer sur LinkedIn</h3>
              <p className="small">{run.result.linkedin.note}</p>
              <a className="btn" href={run.result.linkedin.url} target="_blank" rel="noreferrer noopener">Ouvrir la recherche LinkedIn ↗</a>
            </section>
          )}
          {run.steps.length > 0 && (
            <details className="agent-steps">
              <summary>Comment l’agent a travaillé ({run.steps.length} étapes)</summary>
              <ol>
                {run.steps.map((step, index) => (
                  <li key={`${step.node}-${index}`}><strong>{step.node}</strong> — {step.detail} <span className="muted">({(step.elapsed_ms / 1000).toFixed(1)} s)</span></li>
                ))}
              </ol>
              {run.result && <ul className="muted small">{run.result.limits.map((limit) => <li key={limit}>{limit}</li>)}</ul>}
            </details>
          )}
        </>
      )}
      <p className="note">
        Le score reprend l’analyse « CV × Offre » (technologies et domaines prouvés par votre CV) : ce
        n’est pas une probabilité d’être retenu. Offres lues sur pfebooks.com ; chaque carte renvoie à l’offre d’origine.
      </p>
    </div>
  )
}
