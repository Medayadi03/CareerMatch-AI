import type { JudgeSummary, JudgedTerm } from '../types'
import { Card } from './ui'

const percent = (score: number) => `${Math.round(score * 100)} %`

function Terms({ items, tone }: { items: JudgedTerm[]; tone: string }) {
  return (
    <ul className="chips judged">
      {items.map((t) => (
        <li key={t.term} className={`chip ${tone}`} title={t.reason}>
          {t.term} <span className="muted small">{t.reason.startsWith('contrainte') ? 'contrainte' : percent(t.score)}</span>
        </li>
      ))}
    </ul>
  )
}

/** Terms outside the taxonomy, as the skill judge read them. Nothing to show: no card. */
export function JudgeCard({ judge, source }: { judge?: JudgeSummary | null; source: 'CV' | 'offre' }) {
  if (!judge || (!judge.removed.length && !judge.kept.length)) return null
  return (
    <Card title="Termes évalués par le juge de compétences" icon="⚖" className="judge-card">
      <p className="muted small">
        Termes de l’{source === 'CV' ? 'extraction du CV' : 'offre'} inconnus de la taxonomie, notés par un classifieur
        local (probabilité d’être une compétence). Le score classe les termes ; il ne prouve aucune maîtrise.
      </p>
      {judge.removed.length > 0 && (
        <>
          <h4 className="sub">Retirés : lus comme du bruit, non comptés ({judge.removed.length})</h4>
          <Terms items={judge.removed} tone="removed" />
        </>
      )}
      {judge.kept.length > 0 && (
        <>
          <h4 className="sub">Gardés comme compétences ({judge.kept.length})</h4>
          <Terms items={judge.kept} tone="kept" />
        </>
      )}
    </Card>
  )
}
