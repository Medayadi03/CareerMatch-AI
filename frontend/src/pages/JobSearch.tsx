import { useState } from 'react'

interface Props { suggestions: string[] }

// Simple version: the site builds the search links and opens each source in a new tab.
// No scraping: LinkedIn forbids unauthorised automated access (AGENTS.md); importing offers
// automatically will need an authorised API or the source's permission.
const SOURCES = [
  {
    id: 'linkedin',
    name: 'LinkedIn Emplois',
    description: 'Offres d’emploi, de stage et d’alternance.',
    url: (q: string, where: string, internship: boolean) => {
      const params = new URLSearchParams({ keywords: internship ? `${q} stage` : q })
      if (where) params.set('location', where)
      return `https://www.linkedin.com/jobs/search/?${params.toString()}`
    },
  },
  {
    id: 'pfebooks',
    name: 'PFE Books',
    description: 'Sujets de PFE, PFA et stages d’été en Tunisie.',
    url: (q: string, where: string) => {
      const params = new URLSearchParams({ search_keywords: q })
      if (where) params.set('search_location', where)
      return `https://pfebooks.com/stages/?${params.toString()}`
    },
  },
]

export default function JobSearch({ suggestions }: Props) {
  const [query, setQuery] = useState('')
  const [where, setWhere] = useState('Tunisie')
  const [internship, setInternship] = useState(true)
  const [submitted, setSubmitted] = useState('')

  return (
    <div className="page">
      <header className="page-head">
        <span className="eyebrow">Trouver des offres</span>
        <h1>Que cherchez-vous ?</h1>
        <p className="lead">Décrivez un domaine, un sujet ou un poste : nous préparons la recherche sur LinkedIn et PFE Books.</p>
      </header>
      <form
        className="search-bar"
        role="search"
        onSubmit={(event) => { event.preventDefault(); setSubmitted(query.trim()) }}
      >
        <label htmlFor="q" className="sr-only">Domaine ou sujet</label>
        <input id="q" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="ex. PFE en IA générative, data analyst, DevOps…" maxLength={120} />
        <label htmlFor="where" className="sr-only">Lieu</label>
        <input id="where" className="where" value={where} onChange={(e) => setWhere(e.target.value)} placeholder="Lieu" maxLength={60} />
        <button className="btn primary" type="submit" disabled={!query.trim()}>Rechercher</button>
      </form>
      <label className="toggle">
        <input type="checkbox" checked={internship} onChange={(e) => setInternship(e.target.checked)} />
        Stages et PFE uniquement (LinkedIn)
      </label>
      {suggestions.length > 0 && (
        <div className="suggest">
          <span className="muted small">D’après votre CV :</span>
          {suggestions.map((s) => (
            <button key={s} type="button" className="chip button" onClick={() => { setQuery(s); setSubmitted(s) }}>{s}</button>
          ))}
        </div>
      )}
      {submitted && (
        <div className="grid two sources">
          {SOURCES.map((source) => (
            <a
              key={source.id}
              className={`source card ${source.id}`}
              href={source.url(submitted, where.trim(), internship)}
              target="_blank"
              rel="noreferrer noopener"
            >
              <h3>{source.name} ↗</h3>
              <p className="muted">{source.description}</p>
              <p className="small">Rechercher « {submitted} »{where.trim() ? ` · ${where.trim()}` : ''}</p>
            </a>
          ))}
        </div>
      )}
      <p className="note">
        Astuce : copiez une offre trouvée (texte ou capture d’écran) dans « CV × Offre » pour voir
        votre score et les actions à mener. Les résultats s’ouvrent sur les sites d’origine ; aucune
        donnée n’est récupérée automatiquement.
      </p>
    </div>
  )
}
