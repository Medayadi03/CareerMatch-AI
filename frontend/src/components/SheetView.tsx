import type { SubjectSheet } from '../types'

const PARTS: [keyof SubjectSheet, string][] = [
  ['missions', 'Missions'],
  ['technologies', 'Technologies demandées'],
  ['profile', 'Profil recherché'],
  ['deliverables', 'Livrables'],
  ['conditions', 'Conditions'],
]

// The offer or subject, classified by the shared extraction agents (ADR-059): the same view
// for a search result, a company subject, a PDF subject, a capture or a pasted text.
export default function SheetView({ sheet, open = false }: { sheet: SubjectSheet; open?: boolean }) {
  const parts = PARTS.filter(([key]) => (sheet[key] as string[]).length > 0)
  if (parts.length === 0) return null
  return (
    <details className="subject-sheet" open={open}>
      <summary>Fiche du sujet : missions, technologies, profil</summary>
      <dl>
        {parts.map(([key, label]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd><ul>{(sheet[key] as string[]).map((item) => <li key={item}>{item}</li>)}</ul></dd>
          </div>
        ))}
      </dl>
      {sheet.checked > 0 && (
        <p className="muted small">Vérifiée par règles : {sheet.checked} élément(s) écarté(s) (contact, doublon, compétence répétée en mission).</p>
      )}
    </details>
  )
}
