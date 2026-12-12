import { useState, type FormEvent } from 'react'
import { createToken, deleteAccount, type Account as AccountInfo } from '../api'

interface Props {
  account: AccountInfo
  hasCv: boolean
  applications: number
  onSignOut: () => void
  onDeleted: () => void
}

function McpToken() {
  const [token, setToken] = useState<string | null>(null)
  const [expires, setExpires] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  async function create() {
    if (token === null && !window.confirm('Créer un jeton ? Le jeton précédent cessera de fonctionner.')) return
    setError(null)
    setCopied(false)
    try {
      const created = await createToken()
      setToken(created.token)
      setExpires(new Date(created.expires_at).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' }))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Création impossible.')
    }
  }
  return (
    <section className="card">
      <h2>Assistant IA (MCP)</h2>
      <p className="small muted">
        Pour utiliser CareerMatch depuis un assistant compatible MCP, donnez-lui ce jeton dans la
        variable <code>CAREERMATCH_TOKEN</code> (voir docs/MCP.md). Il donne accès à votre compte :
        ne le partagez pas. Valable 90 jours ; en créer un nouveau désactive l’ancien.
      </p>
      {token && (
        <>
          <div className="token-box">
            <code aria-label="Jeton personnel">{token}</code>
            <button type="button" className="btn ghost small" onClick={() => void navigator.clipboard.writeText(token).then(() => setCopied(true))}>
              {copied ? 'Copié' : 'Copier'}
            </button>
          </div>
          <p className="small muted">Affiché une seule fois. Expire le {expires}.</p>
        </>
      )}
      {error && <p className="error small" role="alert">{error}</p>}
      <button type="button" className="btn ghost small" onClick={() => void create()}>
        {token ? 'Créer un autre jeton' : 'Créer un jeton'}
      </button>
    </section>
  )
}

function DangerZone({ onDeleted }: { onDeleted: () => void }) {
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await deleteAccount(password)
      onDeleted()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Suppression impossible.')
    } finally {
      setBusy(false)
      setPassword('')
    }
  }
  return (
    <section className="card danger-zone">
      <h2>Supprimer mon compte</h2>
      <p className="small muted">
        Efface définitivement votre compte, votre CV analysé, vos candidatures, vos offres importées
        et vos sessions. Cette action est irréversible.
      </p>
      {open ? (
        <form className="auth-form" onSubmit={(event) => void submit(event)}>
          <label className="field">
            <span>Confirmez avec votre mot de passe</span>
            <input type="password" required autoComplete="current-password" value={password} maxLength={128}
              onChange={(e) => setPassword(e.target.value)} />
          </label>
          {error && <p className="error small" role="alert">{error}</p>}
          <div className="hero-actions">
            <button type="submit" className="btn danger" disabled={busy || !password}>
              {busy ? 'Suppression…' : 'Supprimer définitivement'}
            </button>
            <button type="button" className="btn ghost" onClick={() => { setOpen(false); setError(null) }}>Annuler</button>
          </div>
        </form>
      ) : (
        <button type="button" className="btn ghost small" onClick={() => setOpen(true)}>Supprimer mon compte…</button>
      )}
    </section>
  )
}

export default function Account({ account, hasCv, applications, onSignOut, onDeleted }: Props) {
  const since = new Date(account.created_at).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' })
  return (
    <div className="account-page">
      <section className="card">
        <h1>Mon compte</h1>
        <dl>
          {account.name && (<><dt>Nom</dt><dd>{account.name}</dd></>)}
          <dt>E-mail</dt><dd>{account.email}</dd>
          <dt>Membre depuis</dt><dd>{since}</dd>
          <dt>CV</dt><dd>{hasCv ? 'Analysé et enregistré' : 'Aucun CV pour l’instant'}</dd>
          <dt>Candidatures</dt><dd>{applications}</dd>
        </dl>
        <div className="hero-actions">
          <button type="button" className="btn ghost" onClick={onSignOut}>Se déconnecter</button>
        </div>
      </section>
      <McpToken />
      <DangerZone onDeleted={onDeleted} />
    </div>
  )
}
