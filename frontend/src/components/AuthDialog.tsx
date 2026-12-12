import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { signIn, signUp, type Me } from '../api'

export type AuthMode = 'login' | 'signup'

interface Props {
  open: boolean
  mode: AuthMode
  onMode: (mode: AuthMode) => void
  onClose: () => void
  onSignedIn: (me: Me) => void
}

const MIN_PASSWORD = 10

/**
 * Sign-in / sign-up window. Native <dialog> (modal): focus kept inside, Escape closes,
 * the page behind is inert. Password managers work (autocomplete attributes, real form).
 * The server makes every decision (policy, lockout, rate limit); this form only guides.
 */
export default function AuthDialog({ open, mode, onMode, onClose, onSignedIn }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const ids = useId()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(true)
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const element = dialog.current
    if (!element) return
    if (open && !element.open) element.showModal()
    if (!open && element.open) element.close()
  }, [open])

  function switchTo(next: AuthMode) {
    setError(null)
    setPassword('')
    onMode(next)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    if (mode === 'signup' && password.length < MIN_PASSWORD) {
      setError(`Le mot de passe doit contenir au moins ${MIN_PASSWORD} caractères.`)
      return
    }
    setBusy(true)
    try {
      const me = mode === 'signup'
        ? await signUp({ name: name.trim() || null, email: email.trim(), password, remember })
        : await signIn({ email: email.trim(), password, remember })
      setPassword('')
      onSignedIn(me)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Connexion impossible.')
    } finally {
      setBusy(false)
    }
  }

  const signup = mode === 'signup'
  return (
    <dialog
      ref={dialog}
      className="auth-dialog"
      aria-labelledby={`${ids}-title`}
      onCancel={(event) => { event.preventDefault(); onClose() }}
      onClick={(event) => { if (event.target === dialog.current) onClose() }}
    >
      <div className="auth-panel">
        <button type="button" className="auth-close" aria-label="Fermer" onClick={onClose}>×</button>
        <p className="brand auth-brand" aria-hidden="true">Career<span className="accent">Match</span></p>
        <h2 id={`${ids}-title`}>{signup ? 'Créer votre compte' : 'Bon retour parmi nous'}</h2>
        <p className="muted small">
          {signup
            ? 'Un compte garde votre CV, vos candidatures et vos offres d’une visite à l’autre.'
            : 'Connectez-vous pour retrouver votre CV, vos candidatures et vos offres.'}
        </p>

        <div className="segmented auth-tabs" role="tablist" aria-label="Connexion ou inscription">
          <button type="button" role="tab" aria-selected={!signup} className={!signup ? 'active' : ''} onClick={() => switchTo('login')}>
            Connexion
          </button>
          <button type="button" role="tab" aria-selected={signup} className={signup ? 'active' : ''} onClick={() => switchTo('signup')}>
            Inscription
          </button>
        </div>

        <form className="auth-form" onSubmit={(event) => void submit(event)} noValidate={false}>
          {signup && (
            <label className="field">
              <span>Prénom ou nom <span className="muted">(facultatif)</span></span>
              <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={80} />
            </label>
          )}
          <label className="field">
            <span>Adresse e-mail</span>
            <input
              type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
              autoComplete={signup ? 'email' : 'username'} maxLength={254} inputMode="email" autoFocus
            />
          </label>
          <label className="field">
            <span>Mot de passe</span>
            <span className="password-row">
              <input
                type={visible ? 'text' : 'password'} required value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={signup ? 'new-password' : 'current-password'}
                minLength={signup ? MIN_PASSWORD : 1} maxLength={128}
                aria-describedby={signup ? `${ids}-hint` : undefined}
              />
              <button type="button" className="btn ghost small" onClick={() => setVisible(!visible)} aria-pressed={visible}>
                {visible ? 'Masquer' : 'Afficher'}
              </button>
            </span>
            {signup && (
              <span id={`${ids}-hint`} className="small muted">
                Au moins {MIN_PASSWORD} caractères ; une phrase facile à retenir est idéale.
              </span>
            )}
          </label>
          <label className="check">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            <span>Se souvenir de moi sur cet appareil (30 jours)</span>
          </label>
          {error && <p className="error small" role="alert">{error}</p>}
          <button type="submit" className="btn primary block" disabled={busy}>
            {busy ? 'Un instant…' : signup ? 'Créer mon compte' : 'Se connecter'}
          </button>
        </form>

        <p className="small muted auth-switch">
          {signup ? 'Déjà inscrit ? ' : 'Pas encore de compte ? '}
          <button type="button" className="link" onClick={() => switchTo(signup ? 'login' : 'signup')}>
            {signup ? 'Se connecter' : 'Créer un compte'}
          </button>
        </p>
        {signup && (
          <p className="small muted auth-note">
            Données gardées sur ce serveur local : e-mail, mot de passe chiffré (Argon2id), CV
            analysé, candidatures. Tout est supprimable depuis « Mon compte ».
          </p>
        )}
      </div>
    </dialog>
  )
}
