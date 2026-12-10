const PLANNED = [
  { title: 'Plan d’action', text: 'Les lacunes de vos offres cibles, regroupées et classées par impact.' },
  { title: 'Projets suggérés', text: 'Un mini-projet par compétence manquante, pour la prouver dans votre CV.' },
  { title: 'Préparation d’entretien', text: 'Les questions probables du recruteur et comment y répondre avec vos expériences.' },
  { title: 'Suivi', text: 'L’évolution de votre score après chaque version du CV (avec compte utilisateur).' },
]

export default function Coach() {
  return (
    <div className="page">
      <header className="page-head">
        <span className="eyebrow">Bientôt</span>
        <h1>Coach carrière</h1>
        <p className="lead">
          Troisième évaluation de la plateforme, après l’ATS et le recruteur senior. Elle n’est pas
          encore implémentée : voici ce qui est prévu.
        </p>
      </header>
      <div className="grid two">
        {PLANNED.map((item) => (
          <article key={item.title} className="feature planned">
            <span className="tag">planifié</span>
            <h3>{item.title}</h3>
            <p>{item.text}</p>
          </article>
        ))}
      </div>
    </div>
  )
}
