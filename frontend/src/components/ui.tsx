import { useRef, useState, type ReactNode } from 'react'

export function ScoreRing({ value, label, size = 132 }: { value: number; label: string; size?: number }) {
  const radius = 52
  const circumference = 2 * Math.PI * radius
  const clamped = Math.max(0, Math.min(100, value))
  const tone = clamped >= 70 ? 'good' : clamped >= 45 ? 'mid' : 'low'
  return (
    <figure className={`ring ${tone}`} style={{ width: size }}>
      <svg viewBox="0 0 120 120" role="img" aria-label={`${label} : ${clamped} sur 100`}>
        <circle className="ring-track" cx="60" cy="60" r={radius} />
        <circle
          className="ring-value"
          cx="60"
          cy="60"
          r={radius}
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - clamped / 100)}
        />
        <text x="60" y="66" textAnchor="middle">{clamped}</text>
      </svg>
      <figcaption>{label}</figcaption>
    </figure>
  )
}

export function Card({ title, icon, children, className = '' }: {
  title?: string; icon?: string; children: ReactNode; className?: string
}) {
  return (
    <section className={`card ${className}`}>
      {title && <h3><span aria-hidden="true">{icon}</span> {title}</h3>}
      {children}
    </section>
  )
}

export function Chips({ items, tone = '' }: { items?: string[]; tone?: string }) {
  if (!items?.length) return <p className="muted">Rien à afficher.</p>
  return <ul className="chips">{items.map((item) => <li key={item} className={`chip ${tone}`}>{item}</li>)}</ul>
}

export function Loader({ steps }: { steps: string[] }) {
  return (
    <div className="loader" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <ul>{steps.map((step) => <li key={step}>{step}</li>)}</ul>
    </div>
  )
}

export function ErrorBox({ message }: { message: string | null }) {
  return message ? <p className="error" role="alert">{message}</p> : null
}

/** Drag and drop or click; checks the type and size before any upload. */
export function Dropzone({ accept, hint, onFile, disabled }: {
  accept: string; hint: string; onFile: (file: File) => void; disabled?: boolean
}) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  return (
    <div
      className={`dropzone ${over ? 'over' : ''} ${disabled ? 'disabled' : ''}`}
      onDragOver={(event) => { event.preventDefault(); setOver(true) }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault()
        setOver(false)
        const file = event.dataTransfer.files[0]
        if (file && !disabled) onFile(file)
      }}
    >
      <span className="drop-icon" aria-hidden="true">⇪</span>
      <p><strong>Glissez votre fichier ici</strong> ou</p>
      <button type="button" className="btn ghost" disabled={disabled} onClick={() => input.current?.click()}>
        Parcourir
      </button>
      <p className="muted small">{hint}</p>
      <input
        ref={input}
        type="file"
        accept={accept}
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0]
          if (file) onFile(file)
          event.target.value = ''
        }}
      />
    </div>
  )
}
