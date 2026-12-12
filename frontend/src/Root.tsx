import { useEffect, useState } from 'react'
import { getMe, isReady, SESSION_ENDED, signOut, type Me } from './api'
import App from './App'
import AuthDialog, { type AuthMode } from './components/AuthDialog'
import Navbar from './components/Navbar'
import Home from './pages/Home'

type Session = { status: 'checking' } | { status: 'guest' } | { status: 'signed'; me: Me }

// Not personal: only whether an account was ever used on this browser, to open the window
// on « Connexion » rather than « Inscription » for a returning candidate.
const KNOWN = 'careermatch.known'

function known(): boolean {
  try { return window.localStorage.getItem(KNOWN) === '1' } catch { return false }
}

function setKnown(value: boolean) {
  try {
    if (value) window.localStorage.setItem(KNOWN, '1')
    else window.localStorage.removeItem(KNOWN)
  } catch { /* private mode */ }
}

function useOnline(): boolean | null {
  const [online, setOnline] = useState<boolean | null>(null)
  useEffect(() => {
    let active = true
    const check = async () => { const ready = await isReady(); if (active) setOnline(ready) }
    void check()
    const interval = window.setInterval(() => void check(), 15000)
    return () => { active = false; window.clearInterval(interval) }
  }, [])
  return online
}

/**
 * The shell: who is there? A visitor sees the public home page and the sign-in window
 * (opened at once); every feature needs an account. A signed-in candidate gets the app,
 * mounted per account (key): signing out or switching account drops every piece of state.
 */
export default function Root() {
  const online = useOnline()
  const [session, setSession] = useState<Session>({ status: 'checking' })
  const [dialog, setDialog] = useState<AuthMode | null>(null)

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const me = await getMe()
        if (active) setSession({ status: 'signed', me })
      } catch {
        if (!active) return
        setSession({ status: 'guest' })
        setDialog(known() ? 'login' : 'signup')
      }
    })()
    const ended = () => { setSession({ status: 'guest' }); setDialog('login') }
    window.addEventListener(SESSION_ENDED, ended)
    return () => { active = false; window.removeEventListener(SESSION_ENDED, ended) }
  }, [])

  function signedIn(me: Me) {
    setKnown(true)
    setDialog(null)
    setSession({ status: 'signed', me })
  }

  async function leave(deleted = false) {
    if (!deleted) await signOut().catch(() => undefined)
    if (deleted) setKnown(false)
    setSession({ status: 'guest' })
    if (!window.location.hash.startsWith('#importer=')) window.location.hash = 'accueil'
  }

  return (
    <>
      {session.status === 'checking' && <div className="splash" role="status">Chargement…</div>}
      {session.status === 'signed' && (
        <App
          key={session.me.user.id}
          me={session.me}
          online={online}
          onSignOut={() => void leave()}
          onDeleted={() => void leave(true)}
        />
      )}
      {session.status === 'guest' && (
        <>
          <Navbar route="accueil" hasCv={false} online={online} account={null} onSignIn={setDialog} onSignOut={() => undefined} />
          <main id="contenu">
            <Home busy={false} error={null} hasCv={false} onCv={() => setDialog('signup')} guest={setDialog} />
          </main>
        </>
      )}
      <AuthDialog
        open={session.status === 'guest' && dialog !== null}
        mode={dialog ?? 'login'}
        onMode={setDialog}
        onClose={() => setDialog(null)}
        onSignedIn={signedIn}
      />
      <footer className="footer">
        <p>CareerMatch · projet de fin d’études · analyse locale, données gardées sous votre compte jusqu’à leur suppression.</p>
        <p className="muted small">Les scores décrivent l’adéquation d’un CV à une offre écrite, pas une probabilité d’embauche.</p>
      </footer>
    </>
  )
}
