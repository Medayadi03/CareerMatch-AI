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

export interface JudgedTerm { term: string; score: number; reason: string }

/** Skill judge decisions on names outside the taxonomy (absent when there is nothing). */
export interface JudgeSummary { removed: JudgedTerm[]; kept: JudgedTerm[] }

export interface CvResult {
  document_id: string
  status: 'completed' | 'degraded' | 'unavailable'
  model: string
  details_url: string
  candidate: Candidate
  sections: CvSection[]
  skill_judge?: JudgeSummary | null
  /** true: saved in the local database until replaced or deleted */
  kept?: boolean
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
  skill_judge?: JudgeSummary | null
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
  scored?: boolean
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

export interface SkillLine {
  skill: string
  status: string
  kind?: 'technology' | 'domain' | 'unknown'
  assessed?: boolean
  via?: string[]
  evidence?: string[]
}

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

export interface AdaptationTip {
  skill: string
  strength: 'mandatory' | 'optional' | 'mentioned'
  status: string
  domain?: string | null
  base: string[]
  base_project?: string | null
  actions: string[]
}

export interface Adaptation { score?: number | null; gaps: number; adaptable: number; tips: AdaptationTip[] }

export interface MatchResult {
  match_id: string
  offer: string
  score: number
  assessable?: boolean
  main_domain?: string | null
  generic_terms?: string[] | null
  adaptation?: Adaptation | null
  requirement_score: number
  domain_alignment: number
  bonus_points?: number
  bonus_terms?: string[] | null
  verdict: 'fort' | 'bon' | 'partiel' | 'faible' | 'non_evaluable'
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

export interface PassageHit {
  ref: string
  section: string
  label?: string
  text: string
  bm25: number
  bm25_rank?: number | null
  dense: number
  dense_rank: number
  rrf: number
  score: number
  relevance?: 'mots' | 'sens' | null
  reasons: string[]
}

export interface RequirementSemantic {
  term: string
  normalized: string
  strength: 'mandatory' | 'optional' | 'mentioned'
  esco?: { uri: string; label?: string; relation: 'equivalent' | 'broader' }
  matcher_status: string
  status: 'confirme' | 'preuve_possible' | 'aucune_preuve'
  evidence: string[]
  best?: PassageHit
  hits: PassageHit[]
  transferable: { name: string; source: 'taxonomie'; note: string }[]
}

export interface SemanticReport {
  model: string
  passages: number
  requirements: RequirementSemantic[]
  counts: Record<string, number>
  thresholds: Record<string, number>
  elapsed_ms: number
  limits: string[]
}

export interface SearchResult {
  query: string
  expanded: string[]
  model: string
  hits: PassageHit[]
  elapsed_ms: number
}

// ---------- internship search agent (/api/v1/search/internships) ----------
export interface SourceOffer {
  /** 'document': a subject read in a PDF the candidate gave (no web page). */
  source: 'pfebooks' | 'keejob' | 'linkedin' | 'document'
  url: string
  title: string
  company: string | null
  location: string | null
  category: string | null
  types: string[]
  published: string | null
  text: string
  logo: string | null
}

export interface OfferVerdict {
  status: 'completed' | 'degraded' | 'unavailable' | 'error'
  score: number | null
  verdict: MatchResult['verdict'] | null
  assessable: boolean
  mandatory: string | null
  strengths: string[]
  gaps: string[]
  error: string | null
  elapsed_ms: number
  sheet?: SubjectSheet | null
}

// What the offer or subject asks, classified by the shared extraction agents (ADR-059).
export interface SubjectSheet {
  title: string | null
  missions: string[]
  technologies: string[]
  profile: string[]
  deliverables: string[]
  conditions: string[]
  checked: number
}

export interface SearchHit {
  rank: number
  offer: SourceOffer
  prefilter: number
  query_terms: string[]
  cv_skills: string[]
  cv_fields?: string[]
  analysis: OfferVerdict | null
}

/** What the agent understood of the CV (fields worked in, stated intent, keywords). */
/** The account's latest results (GET /api/v1/me/last-search), shown again after a reload. */
export interface LastCompanySearch {
  cv_id: string
  at: number
  result: CompanySearchResult
}

export interface LastSearch {
  cv_id: string
  at: number
  target: number
  result: InternshipSearch
}

/** Keywords the candidate removed from or added to the spontaneous search (kept by account). */
export interface KeywordChoice {
  added: string[]
  removed: string[]
}

/** What a new CV version changed for the search (GET /api/v1/me/cv-change). */
export interface CvChange {
  cv_id: string
  first: boolean
  major: boolean
  reasons: string[]
  added_skills: string[]
  removed_skills: string[]
  added_fields: string[]
  removed_fields: string[]
  keywords: string[]
  at: number
}

export interface CvInterests {
  target_role: string | null
  fields: { field: string; weight: number; skills: string[]; stated: boolean }[]
  skills: string[]
  keywords: string[]
  /** Known terms of the experiences and projects, most repeated first. */
  summary?: { name: string; count: number; entries: number; stated: boolean }[]
  /** Named in the presentation only: wanted, not shown elsewhere in the CV. */
  intents?: string[]
}

export interface AgentStep { node: string; detail: string; elapsed_ms: number }

/** A company's subject below the relevance threshold, or not analysed (score null). */
export interface OtherSubject { offer: SourceOffer; domains: string[]; score: number | null }

/** POST /api/v1/search/company: a company's subjects on PFE Books, analysed for the CV. */
export interface CompanySearchResult {
  company: string
  matched: string[]
  found: number
  analysed: number
  relevant: SearchHit[]
  others: OtherSubject[]
  cited: OtherSubject[]
  steps: AgentStep[]
  limits: string[]
}

export interface InternshipSearch {
  mode: 'query' | 'profile'
  query: string
  location: string
  expanded: string[]
  found: number
  analysed: number
  hits: SearchHit[]
  linkedin: { url: string; note: string }
  interests?: CvInterests | null
  steps: AgentStep[]
  limits: string[]
}

export type SearchEvent =
  | { type: 'step'; step: AgentStep }
  | { type: 'candidates'; found: number; queued: string[]; hits: SearchHit[]; interests: CvInterests | null }
  | { type: 'analysed'; url: string; analysis: OfferVerdict; logo: string | null }
  | { type: 'done'; result: InternshipSearch }
  | { type: 'error'; message: string }

// ---------------------------------------------------------------- LaTeX CV agent (docs/CV_LATEX.md)

export interface TexProposal {
  id: string
  kind: 'orthographe' | 'competence' | 'reformulation'
  line: number
  section: string
  before: string
  after: string
  before_text: string
  after_text: string
  reason: string
  requirements: string[]
  evidence: string[]
}

export interface TexNote {
  requirement: string
  status: 'transferable' | 'adaptable' | 'missing' | 'listed'
  message: string
}

export interface TexReview {
  offer: string
  score: number | null
  proposals: TexProposal[]
  notes: TexNote[]
  rejected: { line: number; reason: string }[]
  steps: { name: string; detail: string; elapsed_ms: number }[]
  limits: string[]
}

export interface TexApplied {
  tex: string
  applied: string[]
  refused: { id: string; reason: string }[]
}

// ---------------------------------------------------------------- subject documents (docs/SUBJECT_DOCUMENTS.md)

export interface SubjectHeading {
  text: string
  page: number
  level: number
  role: 'sujet' | 'domaine' | 'rubrique' | 'titre'
  /** First words written under the title, copied from the PDF. */
  excerpt: string
}

export interface Subject {
  index: number
  title: string
  page: number
  last_page: number
  /** The document's own domain title, as written ('Intelligence artificielle'). */
  section: string | null
  /** Start of the subject's presentation, copied from the PDF. */
  summary: string
  /** Other pages citing this subject (contents, overview): it is shown once. */
  mentions: number[]
  text: string
  domains: string[]
  technologies: string[]
  prefilter: number
  cv_skills: string[]
  analysis: OfferVerdict | null
}

export interface SubjectDocument {
  id: string
  name: string
  kind: 'catalogue' | 'sujet' | 'autre'
  pages: number
  created: number
  outline: SubjectHeading[]
  subjects: Subject[]
  warnings: string[]
  limits: string[]
  /** true: the same PDF was read before, its reading and analyses are given back */
  reused?: boolean
  /** Set when some pages were scans without text, read by local OCR (Tesseract). */
  ocr: ScanReading | null
  method: 'template' | 'labels' | 'contents' | 'repeated_sections' | 'pages' | 'title_size' | 'local_model' | 'whole_document' | 'none' | null
}

export interface ScanReading {
  pages: number[]
  failed: number[]
  mean_confidence: number | null
  low_confidence_lines: number
  corrections: string[]
  elapsed_ms: number
}

export interface SubjectDocumentSummary {
  id: string
  name: string
  kind: SubjectDocument['kind']
  pages: number
  subjects: number
  analysed: number
  best: number | null
  created: number
}
