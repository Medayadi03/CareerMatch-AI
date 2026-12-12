import { useEffect, useRef, useState } from 'react'
import type { Account } from '../api'
import type { Route } from '../routes'

interface Props {
  route: Route
  hasCv: boolean
  online: boolean | null
  account: Account | null
  /** Anonymous visitor: every link but the home page opens the sign-in window. */
  onSignIn: (mode: 'login' | 'signup') => void
  onSignOut: () => void
}

const LINKS: { route: Route; label: string; needsCv?: boolean }[] = [
  { route: 'accueil', label: 'Accueil' },
  { route: 'cv', label: 'Mon CV', needsCv: true },
  { route: 'offre', label: 'CV × Offre', needsCv: true },
  { route: 'recherche', label: 'Trouver des offres' },
  { route: 'coach', label: 'Coach' },
]

function initial(account: Account): string {
  return (account.name || account.email).trim().charAt(0).toUpperCase() || '?'
}

function AccountMenu({ account, onSignOut }: { account: Account; onSignOut: () => void }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !box.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close) }
  }, [open])
  return (
    <div className="account" ref={box}>
      <button type="button" className="account-button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="avatar" aria-hidden="true">{initial(account)}</span>
        <span className="account-name">{account.name || account.email}</span>
      </button>
      {open && (
        <ul className="account-menu" role="menu">
          <li className="who" role="presentation">
            <strong>{account.name || 'Mon compte'}</strong>
            <span className="small muted">{account.email}</span>
          </li>
          <li role="none"><a role="menuitem" href="#compte" onClick={() => setOpen(false)}>Mon compte</a></li>
          <li role="none"><a role="menuitem" href="#recherche" onClick={() => setOpen(false)}>Mes candidatures</a></li>
          <li role="none"><button type="button" role="menuitem" onClick={() => { setOpen(false); onSignOut() }}>Se déconnecter</button></li>
        </ul>
      )}
    </div>
  )
}

export default function Navbar({ route, hasCv, online, account, onSignIn, onSignOut }: Props) {
  return (
    <header className="navbar">
      <a className="brand" href="#accueil" aria-label="CareerMatch, accueil">
        Career<span className="accent">Match</span>
      </a>
      <nav aria-label="Sections principales">
        <ul>
          {LINKS.map((link) => {
            const guest = account === null && link.route !== 'accueil'
            const locked = guest || (link.needsCv && !hasCv)
            return (
              <li key={link.route}>
                <a
                  href={`#${link.route}`}
                  className={`${route === link.route ? 'active' : ''} ${locked ? 'locked' : ''}`}
                  aria-current={route === link.route ? 'page' : undefined}
                  title={guest ? 'Connectez-vous pour accéder à cette page' : locked ? 'Déposez d’abord votre CV' : undefined}
                  onClick={guest ? (event) => { event.preventDefault(); onSignIn('login') } : undefined}
                >
                  {link.label}
                </a>
              </li>
            )
          })}
        </ul>
      </nav>
      <div className="nav-actions">
        <span className={`server ${online === null ? 'checking' : online ? 'ready' : 'unavailable'}`} role="status">
          <span className="dot" aria-hidden="true" />
          {online === null ? 'Connexion…' : online ? 'Serveur prêt' : 'Serveur hors ligne'}
        </span>
        {account ? (
          <AccountMenu account={account} onSignOut={onSignOut} />
        ) : (
          <>
            <button type="button" className="btn ghost small" onClick={() => onSignIn('login')}>Se connecter</button>
            <button type="button" className="btn primary small" onClick={() => onSignIn('signup')}>Créer un compte</button>
          </>
        )}
      </div>
    </header>
  )
}
