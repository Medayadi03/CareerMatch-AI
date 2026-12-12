import { Dropzone, ErrorBox, Loader } from '../components/ui'

interface Props {
  busy: boolean
  error: string | null
  hasCv: boolean
  onCv: (file: File) => void
  /** Visitor without an account: the actions open the sign-in window instead. */
  guest?: (mode: 'login' | 'signup') => void
}

const FEATURES = [
  { n: '01', title: 'Lecture de votre CV', text: 'Identité, formation, expériences, projets, compétences et langues, présentés section par section.' },
  { n: '02', title: 'Filtre ATS', text: 'Ce qu’un logiciel de recrutement lit vraiment : mots-clés de l’offre, critères bloquants, fautes.' },
  { n: '03', title: 'Offres de stage', text: 'Les offres publiées, classées selon votre profil, et les offres LinkedIn que vous importez.' },
  { n: '04', title: 'Recommandations', text: 'Des actions concrètes pour renforcer votre candidature à une offre précise.' },
]

const STEPS = [
  { n: '01', title: 'Déposez votre CV', text: 'Un PDF texte (pas un scan). Analysé localement, gardé dans votre compte jusqu’à ce que vous le supprimiez.' },
  { n: '02', title: 'Découvrez votre tableau de bord', text: 'Vos sections, votre lisibilité ATS et vos fautes éventuelles.' },
  { n: '03', title: 'Ajoutez une offre', text: 'Texte, PDF ou capture LinkedIn : comparaison, score et conseils.' },
]

export default function Home({ busy, error, hasCv, onCv, guest }: Props) {
  return (
    <>
      <section className="hero">
        <div className="hero-text">
          <span className="eyebrow">Stages, PFE et premiers emplois</span>
          <h1>
            Votre CV, lu comme un <span className="gradient">recruteur</span> le lirait.
          </h1>
          <p className="lead">
            CareerMatch lit votre CV, le compare aux offres de stage et vous dit précisément
            quoi corriger et quoi mettre en avant, en citant à chaque fois la ligne de votre CV
            qui le prouve.
          </p>
          <div className="hero-actions">
            <button
              type="button"
              className="btn primary"
              onClick={() => (guest ? guest('signup') : document.getElementById('depot')?.scrollIntoView({ behavior: 'smooth' }))}
            >
              Analyser mon CV
            </button>
            <a
              className="btn ghost"
              href="#recherche"
              onClick={guest ? (event) => { event.preventDefault(); guest('login') } : undefined}
            >
              Trouver des offres
            </a>
          </div>
          <ul className="trust">
            <li>Analyse locale, sans service payant</li>
            <li>CV supprimable à tout moment</li>
            <li>Chaque conclusion a sa source</li>
          </ul>
        </div>
        {guest ? (
          <div className="hero-card locked-card" id="depot">
            <h2>Commencez gratuitement</h2>
            <p className="muted">
              Créez votre compte pour analyser votre CV et voir les offres qui vous correspondent.
              Votre CV, vos candidatures et vos offres sont gardés d’une visite à l’autre.
            </p>
            <div className="hero-actions">
              <button type="button" className="btn primary" onClick={() => guest('signup')}>Créer un compte</button>
              <button type="button" className="btn ghost" onClick={() => guest('login')}>Se connecter</button>
            </div>
          </div>
        ) : (
        <div className="hero-card" id="depot">
          <h2>Déposez votre CV</h2>
          {busy ? (
            <Loader steps={[
              'Lecture du PDF et de sa mise en page',
              'Extraction des sections par le modèle local',
              'Contrôle ATS : lisibilité et orthographe',
            ]} />
          ) : (
            <Dropzone accept="application/pdf,.pdf" hint="PDF, 10 Mo maximum. L’analyse prend environ 30 à 60 secondes." onFile={onCv} />
          )}
          <ErrorBox message={error} />
          {hasCv && !busy && <a className="btn primary block" href="#cv">Voir mon tableau de bord →</a>}
        </div>
        )}
      </section>

      <section className="section">
        <h2 className="section-title">Ce que fait la plateforme</h2>
        <div className="grid four">
          {FEATURES.map((feature) => (
            <article key={feature.title} className="feature">
              <span className="feature-icon" aria-hidden="true">{feature.n}</span>
              <h3>{feature.title}</h3>
              <p>{feature.text}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="section">
        <h2 className="section-title">Comment ça marche</h2>
        <ol className="steps">
          {STEPS.map((step) => (
            <li key={step.n}>
              <span className="step-n">{step.n}</span>
              <h3>{step.title}</h3>
              <p>{step.text}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}
