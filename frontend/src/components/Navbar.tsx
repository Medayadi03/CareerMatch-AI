import type { Route } from '../routes'

interface Props {
  route: Route
  hasCv: boolean
  online: boolean | null
}

const LINKS: { route: Route; label: string; needsCv?: boolean }[] = [
  { route: 'accueil', label: 'Accueil' },
  { route: 'cv', label: 'Mon CV', needsCv: true },
  { route: 'offre', label: 'CV × Offre', needsCv: true },
  { route: 'recherche', label: 'Trouver des offres' },
  { route: 'coach', label: 'Coach IA' },
]

export default function Navbar({ route, hasCv, online }: Props) {
  return (
    <header className="navbar">
      <a className="brand" href="#accueil" aria-label="CareerMatch AI, accueil">
        <span className="brand-mark" aria-hidden="true">CM</span>
        <span>CareerMatch<span className="accent"> AI</span></span>
      </a>
      <nav aria-label="Sections principales">
        <ul>
          {LINKS.map((link) => {
            const locked = link.needsCv && !hasCv
            return (
              <li key={link.route}>
                <a
                  href={`#${link.route}`}
                  className={`${route === link.route ? 'active' : ''} ${locked ? 'locked' : ''}`}
                  aria-current={route === link.route ? 'page' : undefined}
                  title={locked ? 'Déposez d’abord votre CV' : undefined}
                >
                  {link.label}
                </a>
              </li>
            )
          })}
        </ul>
      </nav>
      <span className={`server ${online === null ? 'checking' : online ? 'ready' : 'unavailable'}`} role="status">
        <span className="dot" aria-hidden="true" />
        {online === null ? 'Connexion…' : online ? 'Serveur prêt' : 'Serveur hors ligne'}
      </span>
    </header>
  )
}
