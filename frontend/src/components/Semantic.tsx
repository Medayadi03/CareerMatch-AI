import { useState } from 'react'
import { searchCv } from '../api'
import type { PassageHit, SearchResult, SemanticReport } from '../types'
import { Card, ErrorBox } from './ui'

const STATUS: Record<string, { label: string; tone: string }> = {
  confirme: { label: 'Confirmé', tone: 'good' },
  preuve_possible: { label: 'Preuve possible · à vérifier', tone: 'mid' },
  aucune_preuve: { label: 'Aucune preuve', tone: 'low' },
}
const STRENGTH: Record<string, string> = { mandatory: 'obligatoire', optional: 'souhaitée', mentioned: 'citée' }

const RELEVANCE: Record<string, { label: string; tone: string }> = {
  mots: { label: 'mots exacts', tone: 'good' },
  sens: { label: 'proche par le sens', tone: 'mid' },
}

/** One CV passage: absolute similarity first, then the ranking explanation (BM25, dense, RRF). */
export function Hit({ hit, open = false }: { hit: PassageHit; open?: boolean }) {
  const relevance = hit.relevance ? RELEVANCE[hit.relevance] : null
  return (
    <details className="hit" open={open}>
      <summary>
        <span className="hit-score" title="Similarité cosinus (bge-m3) entre la requête et ce passage">
          {hit.dense.toFixed(2)}
        </span>
        {relevance && <span className={`pill ${relevance.tone}`}>{relevance.label}</span>}
        <span className="hit-text">« {hit.text} »</span>
        <span className="muted small">{hit.section}{hit.label && hit.label !== hit.text ? ` · ${hit.label}` : ''}</span>
      </summary>
      <div className="hit-metrics">
        <span><b>BM25</b> {hit.bm25.toFixed(2)} {hit.bm25_rank ? `(rang ${hit.bm25_rank})` : '(aucun mot commun)'}</span>
        <span><b>Dense</b> cos {hit.dense.toFixed(3)} (rang {hit.dense_rank})</span>
        <span><b>RRF</b> {hit.rrf.toFixed(4)}</span>
        <span title="Relatif : le premier de la liste vaut ~100. Il classe, il ne prouve pas."><b>Rang relatif</b> {Math.round(hit.score * 100)}</span>
      </div>
      <ul className="reasons">{hit.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
    </details>
  )
}

export function SemanticCard({ report, error }: { report: SemanticReport | null; error: string | null }) {
  if (error) return <Card title="Matching sémantique" icon="◇"><p className="warning">Indisponible : {error}</p></Card>
  if (!report) return null
  return (
    <Card title="Matching sémantique (ESCO · BM25 + embeddings · reranking)" icon="◇" className="semantic">
      <div className="sem-summary">
        <span className="pill good">{report.counts.confirme ?? 0} confirmées</span>
        <span className="pill mid">{report.counts.preuve_possible ?? 0} preuves possibles</span>
        <span className="pill low">{report.counts.aucune_preuve ?? 0} sans preuve</span>
        <span className="muted small">
          {report.passages} passages du CV · modèle {report.model} · {(report.elapsed_ms / 1000).toFixed(1)} s ·
          seuil de sens cos ≥ {report.thresholds.sens}
        </span>
      </div>
      <ul className="sem-list">
        {report.requirements.map((r) => (
          <li key={r.term} className="sem-item">
            <div className="sem-head">
              <strong>{r.normalized}</strong>
              <span className="tag">{STRENGTH[r.strength] ?? r.strength}</span>
              <span className={`pill ${STATUS[r.status].tone}`}>{STATUS[r.status].label}</span>
              {r.esco && (
                <a
                  className="esco"
                  href={r.esco.uri}
                  target="_blank"
                  rel="noreferrer noopener"
                  title={r.esco.relation === 'broader' ? 'Concept ESCO plus large : contexte, pas un synonyme' : 'Concept ESCO équivalent'}
                >
                  ESCO{r.esco.relation === 'broader' ? ' (plus large)' : ''} : {r.esco.label ?? 'concept'} ↗
                </a>
              )}
            </div>
            {r.status === 'confirme' && r.evidence.length > 0 && (
              <p className="muted small">Trouvé par le matching : {r.evidence.slice(0, 2).join(' · ')}</p>
            )}
            {r.best && <Hit hit={r.best} open={r.status === 'preuve_possible'} />}
            {r.status === 'aucune_preuve' && <p className="muted small">Aucun passage pertinent dans le CV.</p>}
            {r.transferable.length > 0 && (
              <p className="small transfer">
                Transférable :{' '}
                {r.transferable.map((t) => (
                  <span key={t.name} className="chip soft" title={t.note}>
                    {t.name} · même famille
                  </span>
                ))}
              </p>
            )}
          </li>
        ))}
      </ul>
      <ul className="muted small limits">{report.limits.map((l) => <li key={l}>{l}</li>)}</ul>
    </Card>
  )
}

/** Live search in the CV by meaning: shows the hybrid ranking for any query. */
export function CvSearch({ cvId }: { cvId: string }) {
  const [query, setQuery] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<SearchResult | null>(null)
  async function run(event: React.FormEvent) {
    event.preventDefault()
    if (query.trim().length < 2) return
    setBusy(true)
    setError(null)
    try {
      setResult(await searchCv(cvId, query.trim()))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Erreur inattendue.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card title="Rechercher dans mon CV par le sens" icon="⌕">
      <p className="muted small">
        Testez une compétence : la recherche combine les mots exacts (BM25) et le sens (embeddings bge-m3),
        puis explique le classement. Seuls les passages pertinents sont affichés. Exemple : « vision par ordinateur », « travail en équipe », « déploiement ».
      </p>
      <form className="search-bar compact" onSubmit={run} role="search">
        <label htmlFor="cv-q" className="sr-only">Compétence ou sujet</label>
        <input id="cv-q" value={query} onChange={(e) => setQuery(e.target.value)} maxLength={200} placeholder="Compétence, outil, sujet…" />
        <button className="btn primary" type="submit" disabled={busy || query.trim().length < 2}>{busy ? 'Recherche…' : 'Chercher'}</button>
      </form>
      <ErrorBox message={error} />
      {result && (
        <div className="search-result">
          <p className="muted small">
            Requête élargie : {result.expanded.join(' · ')} · {(result.elapsed_ms / 1000).toFixed(1)} s
          </p>
          {result.hits.length === 0 && (
            <p className="muted">Aucun passage pertinent : ni les mots, ni un sens assez proche (cos ≥ 0,50) dans une phrase du CV.</p>
          )}
          {result.hits.map((hit, i) => <Hit key={`${hit.ref}-${hit.text}`} hit={hit} open={i === 0} />)}
        </div>
      )}
    </Card>
  )
}
