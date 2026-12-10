import { useEffect, useMemo, useRef, useState } from 'react'
import { ErrorBox, ScoreRing } from '../components/ui'
import type { CvInterests, OfferVerdict, SearchHit } from '../types'
import { bookmarklet, type ImportsState } from '../useImports'
import type { SearchRun, SearchState } from '../useInternshipSearch'

interface Props {
  cvId: string | null
  suggestions: string[]
  onAnalyse: (text: string) => void
  search: SearchState
  imports: ImportsState
}

type Status = 'scored' | 'unscored' | 'analysing' | 'queued' | 'listed' | 'failed'
type View = 'all' | 'good'

const COUNTS = [5, 10, 15, 20, 30]
const SECONDS_PER_OFFER = 15 // measured: 7 to 29 s with the local model, cache excluded
const GOOD = 45

const VERDICT: Record<string, string> = {
  fort: 'Très bon alignement', bon: 'Bon alignement', partiel: 'Alignement partiel',
  faible: 'Alignement faible', non_evaluable: 'Non évaluable',
}

function status(hit: SearchHit, run: SearchRun, busy: boolean): Status {
  if (hit.analysis) {
    if (hit.analysis.status === 'error') return 'failed'
    return hit.analysis.assessable && hit.analysis.score != null ? 'scored' : 'unscored'
  }
  if (!busy || !run.queued.includes(hit.offer.url)) return 'listed'
  const next = run.queued.find((url) => !run.analysed.includes(url))
  return next === hit.offer.url ? 'analysing' : 'queued'
}

// Same order as the agent's final ranking, applied live while offers are being analysed.
function ordered(run: SearchRun, busy: boolean): SearchHit[] {
  const weight: Record<Status, number> = { scored: 0, unscored: 1, failed: 1, analysing: 2, queued: 3, listed: 4 }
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

function duration(count: number): string {
  const minutes = Math.max(1, Math.round((count * SECONDS_PER_OFFER) / 60))
  return `environ ${minutes} min`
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
    <span className="company-logo monogram" aria-hidden="true" style={{ background: `hsl(${hue(name)} 30% 34%)` }}>
      {initials(name)}
    </span>
  )
}

function Coverage({ value }: { value: string }) {
  const [covered, total] = value.split('/').map(Number)
  const ratio = total > 0 ? Math.min(1, covered / total) : 0
  return (
    <div className="coverage small" title="Compétences obligatoires de l’offre prouvées par votre CV">
      <span>Compétences obligatoires couvertes</span>
      <span className="coverage-bar"><span style={{ width: `${Math.round(ratio * 100)}%` }} /></span>
      <strong>{value}</strong>
    </div>
  )
}

function Analysis({ analysis }: { analysis: OfferVerdict }) {
  if (analysis.status === 'error') return <p className="muted small">Analyse indisponible ({analysis.error}).</p>
  return (
    <div className="job-body">
      {analysis.verdict && <p className="small"><strong>{VERDICT[analysis.verdict]}</strong></p>}
      {analysis.mandatory && <Coverage value={analysis.mandatory} />}
      {analysis.strengths.length > 0 && (
        <ul className="chips" aria-label="Exigences prouvées par votre CV">
          {analysis.strengths.map((s) => <li key={s} className="chip kept">{s}</li>)}
        </ul>
      )}
      {analysis.gaps.length > 0 && (
        <ul className="chips" aria-label="Compétences obligatoires absentes de votre CV">
          {analysis.gaps.map((s) => <li key={s} className="chip missing">Manque : {s}</li>)}
        </ul>
      )}
    </div>
  )
}

function JobCard({ hit, state, onAnalyse, extra }: {
  hit: SearchHit; state: Status; onAnalyse: (text: string) => void; extra?: React.ReactNode
}) {
  const { offer, analysis } = hit
  const company = offer.company ?? offer.title
  const when = ago(offer.published)
  return (
    <li className={`job card ${state}`}>
      <div className="job-head">
        <CompanyLogo name={company} src={offer.logo} />
        <div className="job-title">
          <h3>{offer.url ? <a href={offer.url} target="_blank" rel="noreferrer noopener">{offer.title}</a> : offer.title}</h3>
          <p className="muted small">
            <span className="source-mark">{offer.source === 'linkedin' ? 'LinkedIn' : 'PFE Books'}</span>
            {[offer.company, offer.location, when].filter(Boolean).join(' · ')}
          </p>
          {offer.types.length > 0 && <ul className="tags">{offer.types.map((t) => <li key={t}>{t}</li>)}</ul>}
        </div>
        <div className="job-score">
          {state === 'scored' && analysis?.score != null && <ScoreRing value={analysis.score} label="score" size={78} />}
          {state === 'analysing' && <span className="pill live"><span className="spinner small" aria-hidden="true" /> analyse en cours</span>}
          {state === 'queued' && <span className="pill">en attente</span>}
          {state === 'unscored' && <span className="pill">non évaluable</span>}
          {state === 'failed' && <span className="pill low">erreur</span>}
          {state === 'listed' && <span className="pill">non analysée</span>}
        </div>
      </div>
      {analysis && <Analysis analysis={analysis} />}
      {state === 'analysing' && <div className="shimmer" aria-hidden="true" />}
      {!analysis && hit.cv_skills.length > 0 && (
        <p className="muted small">Vos compétences citées dans l’offre : {hit.cv_skills.slice(0, 6).join(', ')}</p>
      )}
      <div className="job-actions">
        <button type="button" className="btn small" onClick={() => onAnalyse(offer.text)}>Analyse complète</button>
        {offer.url && <a className="btn ghost small" href={offer.url} target="_blank" rel="noreferrer noopener">Voir l’offre d’origine</a>}
        {extra}
      </div>
    </li>
  )
}

function Reading({ interests }: { interests: CvInterests }) {
  const top = Math.max(...interests.fields.map((f) => f.weight), 1)
  return (
    <section className="reading" aria-label="Ce que l’agent a compris de votre CV">
      <div>
        <h2>Ce que l’agent a retenu de votre CV</h2>
        {interests.fields.length === 0
          ? <p className="muted small">Aucun domaine reconnu : l’agent s’appuie sur vos compétences.</p>
          : (
            <ul>
              {interests.fields.slice(0, 5).map((f) => (
                <li key={f.field}>
                  <span className="field-bar" style={{ width: `${Math.round(10 + 60 * (f.weight / top))}px` }} aria-hidden="true" />
                  <strong>{f.field}</strong>
                  <span className="muted"> — {f.skills.slice(0, 4).join(', ') || 'cité dans votre présentation'}{f.stated ? ' · cité dans votre présentation' : ''}</span>
                </li>
              ))}
            </ul>
          )}
      </div>
      <p className="keywords">
        {interests.target_role && <>Poste visé : <strong>{interests.target_role}</strong><br /></>}
        Recherches lancées : dernières offres publiées{interests.keywords.length > 0 && `, ${interests.keywords.join(', ')}`}.
      </p>
    </section>
  )
}

function Progress({ run, busy }: { run: SearchRun; busy: boolean }) {
  if (!busy) return null
  const total = run.queued.length
  const done = run.analysed.length
  const current = run.hits.find((h) => h.offer.url === run.queued.find((u) => !run.analysed.includes(u)))
  const label = run.found === null
    ? (run.mode === 'profile' ? 'Lecture de votre CV et des offres publiées…' : 'Lecture des offres publiées…')
    : total === 0 ? 'Classement…' : `Analyse ${Math.min(done + 1, total)} sur ${total}${current ? ` : ${current.offer.title}` : ''}`
  return (
    <div className="search-progress" role="status" aria-live="polite">
      <div className="progress-line"><span className="spinner" aria-hidden="true" /><span>{label}</span></div>
      <span className="progress-bar"><span style={{ width: `${total ? Math.round((done / total) * 100) : 4}%` }} /></span>
      <p className="muted small">
        Chaque offre reçoit la même analyse que la page « CV × Offre ». Les résultats s’affichent au fur et à mesure
        {total > 0 && ` ; il reste ${duration(total - done)}`}.
      </p>
    </div>
  )
}

function Stats({ run }: { run: SearchRun }) {
  const scored = run.hits.flatMap((h) => (h.analysis?.assessable && h.analysis.score != null ? [h.analysis.score] : []))
  return (
    <div className="stats">
      <div><strong>{run.found ?? '—'}</strong><span>offres trouvées</span></div>
      <div><strong>{run.analysed.length}</strong><span>analysées en détail</span></div>
      <div><strong>{scored.length ? Math.max(...scored) : '—'}</strong><span>meilleur score</span></div>
      <div><strong>{scored.filter((s) => s >= GOOD).length}</strong><span>bons scores (≥ {GOOD})</span></div>
    </div>
  )
}

function BookmarkletLink() {
  const link = useRef<HTMLAnchorElement>(null)
  // React refuses javascript: URLs in JSX; the bookmarklet is set on the element directly.
  useEffect(() => { link.current?.setAttribute('href', bookmarklet(window.location.origin)) }, [])
  return (
    <a ref={link} className="btn bookmarklet" onClick={(event) => event.preventDefault()} title="Glissez ce bouton dans votre barre de favoris">
      Envoyer à CareerMatch
    </a>
  )
}

function LinkedIn({ imports, cvId, url, onAnalyse }: {
  imports: ImportsState; cvId: string | null; url: string; onAnalyse: (text: string) => void
}) {
  return (
    <section className="card linkedin-card imports">
      <h3>Offres LinkedIn</h3>
      <p className="small">
        LinkedIn interdit la lecture automatique de ses pages : CareerMatch ne s’y connecte jamais. À la
        place, envoyez en un clic les offres que vous consultez ; elles sont analysées et classées comme les autres.
      </p>
      <ol className="bookmarklet-steps">
        <li>Glissez ce bouton dans la barre de favoris de votre navigateur : <BookmarkletLink /></li>
        <li><a href={url} target="_blank" rel="noreferrer noopener">Ouvrez la recherche de stages sur LinkedIn</a> et cliquez sur une offre.</li>
        <li>Cliquez sur le favori « Envoyer à CareerMatch ». L’offre apparaît ici. Si la description n’est pas trouvée, sélectionnez son texte puis cliquez à nouveau.</li>
      </ol>
      {imports.offers.length > 0 && (
        <>
          <div className="toolbar">
            <span className="muted small">{imports.offers.length} offre(s) importée(s){!cvId && ' — déposez votre CV pour les analyser'}</span>
            <button type="button" className="btn ghost small" onClick={imports.clear}>Tout retirer</button>
          </div>
          <ol className="jobs">
            {imports.offers.map((offer, index) => {
              const state = imports.analyses[offer.id]
              const hit: SearchHit = {
                rank: index + 1,
                offer: {
                  source: 'linkedin', url: offer.url ?? '', title: offer.title ?? 'Offre LinkedIn', company: offer.company,
                  location: null, category: null, types: [], published: new Date(offer.received).toUTCString(), text: offer.text, logo: null,
                },
                prefilter: 0, query_terms: [], cv_skills: [], analysis: state?.analysis ?? null,
              }
              const cardState: Status = !state ? (cvId ? 'queued' : 'listed')
                : state.status === 'analysing' ? 'analysing'
                  : state.status === 'error' ? 'failed'
                    : state.analysis?.assessable && state.analysis.score != null ? 'scored' : 'unscored'
              return (
                <JobCard key={offer.id} hit={hit} state={cardState} onAnalyse={onAnalyse}
                  extra={<button type="button" className="btn ghost small" onClick={() => imports.remove(offer.id)}>Retirer</button>} />
              )
            })}
          </ol>
        </>
      )}
    </section>
  )
}

export default function JobSearch({ cvId, suggestions, onAnalyse, search, imports }: Props) {
  const { query, setQuery, where, setWhere, count, setCount, busy, run, start } = search
  const [view, setView] = useState<View>('all')
  const [type, setType] = useState<string | null>(null)
  const [showOthers, setShowOthers] = useState(false)

  // Spontaneous search: opening the page with an analysed CV and no result runs the agent
  // for the profile, without typing anything.
  useEffect(() => {
    if (cvId && !run && !busy) void start(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cvId])

  const hits = useMemo(() => (run ? ordered(run, busy) : []), [run, busy])
  const analysed = hits.filter((h) => h.analysis || (run && status(h, run, busy) !== 'listed'))
  const others = hits.filter((h) => !analysed.includes(h))
  const types = [...new Set(analysed.flatMap((h) => h.offer.types))].sort()
  const visible = analysed.filter((hit) => {
    const score = hit.analysis?.assessable ? hit.analysis.score : null
    if (view === 'good' && (score == null || score < GOOD)) return false
    return !type || hit.offer.types.includes(type)
  })
  const linkedinUrl = run?.result?.linkedin.url
    ?? `https://www.linkedin.com/jobs/search/?${new URLSearchParams({ keywords: `stage ${query}`.trim(), location: where || 'Tunisie', f_E: '1' })}`

  return (
    <div className="page job-search">
      <header className="page-head">
        <span className="eyebrow">Recherche de stage</span>
        <h1>{run?.mode === 'profile' ? 'Les stages qui correspondent à votre profil' : 'Trouvez le stage qui vous correspond'}</h1>
        <p className="lead">
          L’agent lit les offres publiées sur PFE Books, compare chacune à votre CV et les classe. Cherchez une
          technologie ou un domaine, ou laissez-le partir de votre profil.
        </p>
      </header>
      {!cvId && <p className="note">Déposez d’abord votre CV sur l’accueil : chaque offre est comparée à votre profil.</p>}

      <div>
        <form className="search-bar" role="search" onSubmit={(event) => { event.preventDefault(); void start(query) }}>
          <label htmlFor="q" className="sr-only">Technologie ou domaine</label>
          <input id="q" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Python, data science, DevOps…" maxLength={80} disabled={busy} />
          <label htmlFor="where" className="sr-only">Lieu</label>
          <input id="where" className="where" value={where} onChange={(e) => setWhere(e.target.value)} placeholder="Lieu" maxLength={60} disabled={busy} />
          <button className="btn primary" type="submit" disabled={!cvId || query.trim().length < 2 || busy}>Rechercher</button>
        </form>
        <div className="search-options">
          <label>
            Offres à analyser en détail
            <select value={count} onChange={(e) => setCount(Number(e.target.value))} disabled={busy}>
              {COUNTS.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <span>{duration(count)} la première fois, quelques secondes ensuite.</span>
        </div>
        <div className="suggest">
          <button type="button" className={`chip button profile ${run?.mode === 'profile' ? 'active' : ''}`} disabled={busy || !cvId} onClick={() => void start(null)}>
            D’après tout mon CV
          </button>
          {suggestions.map((s) => (
            <button key={s} type="button" className="chip button" disabled={busy || !cvId} onClick={() => void start(s)}>{s}</button>
          ))}
        </div>
      </div>

      {run && (
        <>
          <p className="muted small run-label">
            {run.mode === 'profile' ? `Recherche d’après votre CV · ${run.location}` : `« ${run.query} » · ${run.location}`}
          </p>
          {run.mode === 'profile' && run.interests && <Reading interests={run.interests} />}
          <Progress run={run} busy={busy} />
          <ErrorBox message={run.error} />
          {run.found !== null && <Stats run={run} />}
          {analysed.length > 0 && (
            <div className="toolbar" role="toolbar" aria-label="Filtrer les offres analysées">
              <div className="segmented">
                {([['all', 'Toutes les offres analysées'], ['good', `Bons scores (≥ ${GOOD})`]] as const).map(([key, label]) => (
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
          {run.found === 0 && !busy && <p className="note">Aucune offre trouvée. Essayez une recherche plus large, ou LinkedIn ci-dessous.</p>}
          {visible.length > 0 && (
            <ol className="jobs">
              {visible.map((hit) => <JobCard key={hit.offer.url} hit={hit} state={status(hit, run, busy)} onAnalyse={onAnalyse} />)}
            </ol>
          )}
          {analysed.length > 0 && visible.length === 0 && (
            <p className="note">Aucune offre analysée n’atteint ce filtre. Analysez plus d’offres ou élargissez la recherche.</p>
          )}
          {others.length > 0 && !busy && (
            <>
              <button type="button" className="btn ghost more-offers" onClick={() => setShowOthers(!showOthers)} aria-expanded={showOthers}>
                {showOthers ? 'Masquer' : 'Voir'} les {others.length} autres offres trouvées (non analysées)
              </button>
              {showOthers && (
                <ol className="jobs">
                  {others.map((hit) => <JobCard key={hit.offer.url} hit={hit} state="listed" onAnalyse={onAnalyse} />)}
                </ol>
              )}
            </>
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

      <LinkedIn imports={imports} cvId={cvId} url={linkedinUrl} onAnalyse={onAnalyse} />

      <p className="note">
        Le score reprend l’analyse « CV × Offre » (technologies et domaines prouvés par votre CV) : ce n’est pas une
        probabilité d’être retenu. Chaque carte renvoie à l’offre d’origine.
      </p>
    </div>
  )
}
