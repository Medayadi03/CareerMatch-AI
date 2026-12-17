import { useEffect, useMemo, useRef, useState } from 'react'
import { analyseSubject, deleteSubjectDocument, getSubjectDocument, listSubjectDocuments, readSubjectDocument } from './api'
import type { Subject, SubjectDocument, SubjectDocumentSummary } from './types'

/** Subjects analysed right after reading a PDF: the most relevant to the CV first (0 token). */
export const AUTO_ANALYSE = 8
/** « bon » and « fort » verdicts: the subject joins the search list (app/subjects/service.py). */
export const GOOD = 55
/** Below « partiel »: shown among the other subjects, with its domain and title. */
export const PARTIAL = 35

export interface GoodSubject { document: { id: string; name: string }; subject: Subject }
interface Task { id: string; index: number }

export interface SubjectsState {
  documents: SubjectDocumentSummary[]
  current: SubjectDocument | null
  reading: boolean
  error: string | null
  /** The subject being analysed (the model extracts it once, then it is kept). */
  analysing: Task | null
  queue: Task[]
  /** Subjects of every document with a good percentage: shown in the search list too. */
  good: GoodSubject[]
  read: (file: File) => Promise<void>
  open: (id: string) => Promise<void>
  analyse: (index: number) => void
  remove: (id: string) => Promise<void>
}

/** Same key as the server (app/subjects/service.py subject_url): applications, search list. */
export function subjectKey(documentId: string, index: number): string {
  return `document://${documentId}/${index}`
}

export function scoreOf(subject: Subject): number | null {
  const analysis = subject.analysis
  return analysis?.assessable && analysis.score != null ? analysis.score : null
}

/** The relevant subjects not analysed yet, best quick ranking first. */
function relevant(document: SubjectDocument): Task[] {
  return document.subjects
    .filter((s) => s.analysis === null && s.prefilter > 0)
    .sort((a, b) => b.prefilter - a.prefilter)
    .slice(0, AUTO_ANALYSE)
    .map((s) => ({ id: document.id, index: s.index }))
}

function message(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

export function useSubjects(cvId: string | null): SubjectsState {
  const [documents, setDocuments] = useState<SubjectDocumentSummary[]>([])
  const [loaded, setLoaded] = useState<Record<string, SubjectDocument>>({})
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [reading, setReading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [queue, setQueue] = useState<Task[]>([])
  const [analysing, setAnalysing] = useState<Task | null>(null)

  const keep = (document: SubjectDocument) => setLoaded((all) => ({ ...all, [document.id]: document }))
  const refreshList = () => listSubjectDocuments().then(setDocuments).catch(() => undefined)

  // The account's documents, scored for the current CV; those with good subjects are loaded
  // so the search page can list them. A new CV version rescores them (no model call).
  useEffect(() => {
    if (!cvId) return
    let active = true
    void (async () => {
      const list = await listSubjectDocuments().catch(() => [] as SubjectDocumentSummary[])
      if (!active) return
      setDocuments(list)
      const wanted = list.filter((d, i) => i === 0 || (d.best ?? 0) >= GOOD)
      const full = await Promise.all(wanted.map((d) => getSubjectDocument(d.id, cvId).catch(() => null)))
      if (!active) return
      setLoaded(Object.fromEntries(full.filter((d): d is SubjectDocument => d !== null).map((d) => [d.id, d])))
      setCurrentId((id) => id ?? list[0]?.id ?? null)
    })()
    return () => { active = false }
  }, [cvId])

  // One analysis at a time (one local GPU): the queue runs in the background, in handlers
  // (refs hold the live queue; the state copies are what the page shows).
  const queueRef = useRef<Task[]>([])
  const runningRef = useRef(false)
  const cvRef = useRef(cvId)
  useEffect(() => { cvRef.current = cvId }, [cvId])

  function pump() {
    const cv = cvRef.current
    if (runningRef.current || !cv) return
    const task = queueRef.current.shift()
    setQueue([...queueRef.current])
    if (!task) return
    runningRef.current = true
    setAnalysing(task)
    analyseSubject(task.id, task.index, cv)
      .then((subject) => {
        setLoaded((all) => {
          const document = all[task.id]
          if (!document) return all
          const subjects = document.subjects.map((s) => (s.index === subject.index ? subject : s))
          return { ...all, [task.id]: { ...document, subjects } }
        })
        void refreshList()
      })
      .catch((e: unknown) => setError(message(e, 'Analyse du sujet impossible.')))
      .finally(() => { runningRef.current = false; setAnalysing(null); pump() })
  }

  function enqueue(tasks: Task[]) {
    const same = (a: Task, b: Task) => a.id === b.id && a.index === b.index
    queueRef.current = [...tasks, ...queueRef.current.filter((t) => !tasks.some((n) => same(n, t)))]
    pump()
    setQueue([...queueRef.current])
  }

  const current = currentId ? loaded[currentId] ?? null : null
  const good = useMemo(
    () => Object.values(loaded).flatMap((document) => document.subjects
      .filter((s) => (scoreOf(s) ?? 0) >= GOOD)
      .map((subject) => ({ document: { id: document.id, name: document.name }, subject }))),
    [loaded],
  )

  return {
    documents, current, reading, error, analysing, queue, good,
    read: async (file) => {
      if (!cvId) return
      setReading(true)
      setError(null)
      try {
        const document = await readSubjectDocument(file, cvId)
        keep(document)
        setCurrentId(document.id)
        enqueue(relevant(document))
        void refreshList()
      } catch (e) {
        setError(message(e, 'Lecture du document impossible.'))
      } finally {
        setReading(false)
      }
    },
    open: async (id) => {
      if (!cvId) return
      setError(null)
      try {
        const document = await getSubjectDocument(id, cvId)
        keep(document)
        setCurrentId(id)
        enqueue(relevant(document))
      } catch (e) {
        setError(message(e, 'Document indisponible.'))
      }
    },
    analyse: (index) => {
      if (!currentId) return
      enqueue([{ id: currentId, index }])
    },
    remove: async (id) => {
      try {
        await deleteSubjectDocument(id)
        setLoaded((all) => Object.fromEntries(Object.entries(all).filter(([key]) => key !== id)))
        queueRef.current = queueRef.current.filter((t) => t.id !== id)
        setQueue([...queueRef.current])
        if (currentId === id) setCurrentId(null)
        await refreshList()
      } catch (e) {
        setError(message(e, 'Suppression impossible.'))
      }
    },
  }
}
