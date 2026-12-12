import { useEffect, useState } from 'react'

export type Route = 'accueil' | 'cv' | 'offre' | 'recherche' | 'coach' | 'compte'
const ROUTES: Route[] = ['accueil', 'cv', 'offre', 'recherche', 'coach', 'compte']

function current(): Route {
  // '#importer=...' is an offer sent by the LinkedIn bookmarklet: shown on the search page.
  if (window.location.hash.startsWith('#importer=')) return 'recherche'
  const hash = window.location.hash.replace('#', '') as Route
  return ROUTES.includes(hash) ? hash : 'accueil'
}

/** Hash navigation (#cv, #offre…): no router dependency for six pages (ADR-005). */
export function useRoute(): [Route, (route: Route) => void] {
  const [route, setRoute] = useState<Route>(current)
  useEffect(() => {
    const onChange = () => { setRoute(current()); window.scrollTo({ top: 0 }) }
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return [route, (next) => { window.location.hash = next }]
}
