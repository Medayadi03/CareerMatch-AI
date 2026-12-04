// Contracts of the backend responses used by the site (subset of the Pydantic models).

export interface Dates { text: string; start?: string; end?: string; current?: boolean }

export interface Item {
  ref: string
  title?: string
  organization?: string
  location?: string
  dates?: Dates
  description?: string[]
  technologies?: string[]
}

export interface CvSection {
  ref: string
  title: string | null
  type: string
  items?: Item[]
  subsections?: { title: string; items: Item[] }[]
  skills?: Record<string, string[]>
  languages?: { ref: string; name: string; level?: string; cefr?: string }[]
  certifications?: { ref: string; name: string; issuer?: string; date?: Dates }[]
  text?: string[]
}

export interface Candidate {
  full_name?: string
  headline?: string
  location?: string
  target_role?: string
  presentation?: string
  email?: string
  phone?: string
  linkedin?: string
  github?: string
  portfolio?: string
}

export interface CvResult {
  document_id: string
  status: 'completed' | 'degraded' | 'unavailable'
  model: string
  details_url: string
  candidate: Candidate
  sections: CvSection[]
}

export interface OfferResult {
  offer_id: string
  source_type: 'texte' | 'pdf' | 'image'
  status: 'completed' | 'degraded' | 'unavailable'
  mandatory_skills: string[]
  preferred_skills: string[]
  project_technologies: string[]
  education_requirements: string[]
  responsibilities: string[]
  deliverables: string[]
  constraints: string[]
  position?: { title?: string; company?: string; location?: string; contract_type?: string }
  languages?: { name: string; level?: string }[]
  soft_skills?: string[]
  warnings?: string[]
}

export type CheckStatus = 'ok' | 'info' | 'warning' | 'error'

export interface EvidenceRef { section: string; item: string; label?: string; text: string }

export interface KeywordResult {
  term: string
  normalized: string
  category: string
  strength: 'mandatory' | 'optional' | 'mentioned'
  status: 'trouve_litteral' | 'trouve_normalise' | 'non_trouve'
  lexical: { found: boolean; cv_form?: string }
  normalized_match: { found: boolean; via?: string; cv_form?: string; evidence: EvidenceRef[] }
  demonstrated: boolean
}

export interface EligibilityCriterion {
  criterion: string
  status: 'satisfait' | 'non_satisfait' | 'a_verifier' | 'non_applicable'
  blocking: boolean
  required?: string
  candidate?: string
  message: string
}

export interface AtsReport {
  ats_version: string
  language: 'fr' | 'en'
  eligibility: {
    status: 'eligible' | 'a_verifier' | 'non_eligible' | 'cv_seul' | 'offre_insuffisante'
    reason: string
    criteria: EligibilityCriterion[]
  }
  scores: {
    readability: number
    lexical_match?: number
    normalized_match?: number
    mandatory_found?: number
    mandatory_total?: number
    language_issues: number
    technology_spelling_issues: number
  }
  parsing: { id: string; status: CheckStatus; message: string }[]
  keywords?: KeywordResult[]
  language_issues: { line_id: string; word: string; suggestion: string; kind: string; context: string }[]
  technology_spelling: { line_id: string; found: string; correct: string; kind: string; context: string }[]
  recommendations: string[]
  limits: string[]
}

export interface SkillLine { skill: string; status: string; via?: string[]; evidence?: string[] }

export interface EntrySignal {
  ref: string
  section: string
  label: string
  requirements: string[]
  contribution?: string | null
  depth: string[]
  metrics: string[]
  team?: string | null
}

export interface MatchResult {
  match_id: string
  offer: string
  score: number
  requirement_score: number
  domain_alignment: number
  verdict: 'fort' | 'bon' | 'partiel' | 'faible'
  mandatory: { covered: number; total: number }
  optional: { covered: number; total: number }
  skills: { mandatory?: SkillLine[]; optional?: SkillLine[]; mentioned?: SkillLine[] }
  ats: {
    eligibility: string
    reason: string
    lexical_match?: number
    normalized_match?: number
    mandatory_found?: number
    mandatory_total?: number
    readability: number
  }
  senior: {
    entries: EntrySignal[]
    unused_skills: string[]
    wording: string[]
    links: string[]
    disagreements: string[]
  }
  review?: {
    eligibility?: string
    summary: string
    strengths?: string[]
    gaps?: string[]
    advice?: string[]
    interview_questions?: string[]
  }
  warnings?: string[]
}
