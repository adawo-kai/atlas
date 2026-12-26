import type { FeatureCollection, Geometry } from 'geojson'

export type Role = 'owner' | 'admin' | 'planner' | 'analyst' | 'editor' | 'viewer'
export type Units = 'metric' | 'imperial'
export interface List<T> { items: T[]; total: number; limit: number; offset: number }
export interface User { id: string; email: string; name: string; locale: 'en' | 'ru'; units: Units; timezone: string; two_step: boolean; recovery_left: number }
export interface Org { id: string; name: string; role: Role; permissions: string[]; default_locale: 'en' | 'ru'; retention_days?: number }
export interface Me { user: User; organizations: Org[]; unread: number }
export type BBox = [number, number, number, number]
export interface Workspace {
  id: string; org_id: string; name: string; city: string; country: string | null; description: string | null; bbox: BBox; metric_srid: number
  visibility: 'org' | 'restricted'; is_demo: boolean; created_at: string; role: Role; permissions: string[]; organization: { id: string; name: string }
  datasets?: number; features?: number; loading_job?: Job | null
}
export interface Job {
  id: string; kind: string; status: 'queued' | 'running' | 'succeeded' | 'failed'; progress: number; step: string | null; name: string | null; file_name?: string | null
  result: Record<string, unknown> | null; error_code: string | null; error: string | null; attempts: number; created_at: string; started_at: string | null; finished_at: string | null
  dataset_id: string | null; user: string | null; can_retry: boolean
}
export interface LayerStyle { color?: string | null; outline?: string | null; width?: number | null; radius?: number | null; extrude?: boolean | null; label?: boolean | null; dash?: boolean | null }
export interface Layer {
  id: string; name: string; description: string | null; group: string; category: string | null; filter: { kinds?: string[]; name?: string } | null; style: LayerStyle; visible: boolean; opacity: number; position: number
  min_zoom: number; max_zoom: number; revision: number; updated_at: string; geometry?: Partial<Record<'point' | 'line' | 'polygon', number>>
  dataset_id: string | null; run_id: string | null; version_id: string | null; count: number | null; kinds: { kind: string | null; count: number }[]
  source: { dataset: string; provider: string | null; attribution: string | null; license: string | null; synthetic: boolean } | null
}
export interface LayerSet { id: string; name: string; description: string | null; revision: number; layers: { id: string; name: string; visible: boolean }[]; created_by: string | null; updated_at: string }
export interface Version {
  id: string; number: number; observed_on: string | null; file_name: string | null; file_sha256: string | null; source_srid: number | null; feature_count: number; rejected_count: number; repaired_count: number
  geometry_types: { type: string; count: number }[] | null; bbox: BBox | null; created_at: string; active: boolean
  made_from: string | null; corrections: { codes: string[]; removed: number; moved: number; renamed: number } | null
}
export interface Dataset {
  id: string; name: string; description: string | null; category: string; provider: string | null; source_url: string | null; license: string | null; attribution: string | null; scale_note: string | null; limitations: string | null
  origin: string; is_synthetic: boolean; created_at: string; updated_at: string; active_version_id: string | null; versions: Version[]; job: Job | null
}
/** One check of one version of a dataset. */
export interface QualityHead {
  id: string; dataset_id: string; version_id: string; version: number | null; status: Job['status']; objects: number | null; clean: number | null; clean_share: number | null; errors: number | null; warnings: number | null
  error: string | null; created_at: string; finished_at: string | null; created_by: string | null; rules: string | null
}
export interface QualityRow { id: string; name: string; category: string; origin: string; report: QualityHead | null; outdated: boolean }
export interface QualityFinding { code: string; group: string; severity: 'error' | 'warning' | 'info'; count: number; share: number | null; stored: number; fix: boolean; title: string; why: string; correction: string | null }
export interface QualityDetail extends QualityHead {
  dataset: string; origin: string; outdated: boolean; drafts_affected: number; history: QualityHead[]; previous: (QualityHead & { issues: Record<string, number> }) | null; correction: Job | null
  summary: { issues: QualityFinding[]; categories: { category: string; count: number; named: number | null; typed: number | null; identified: number | null }[]; facts: { extent_share: number | null } } | null
}
export interface Metric { key: string; kind: 'observed' | 'calculated' | 'assumption' | 'hypothetical' | 'estimated'; unit: string; value: number | null; label: string; text: string | null }
export interface MetricRef { key: string; unit: string; label: string }
export type Cell = string | number | null | MetricRef
export interface Table { key: string; title: string; columns: { key: string; unit: string; label: string }[]; rows: Cell[][] }
export interface Source {
  dataset_id: string; version_id: string; name: string; provider: string | null; license: string | null; url: string | null; attribution: string | null; observed_on: string | null; version: number; features_used: number; synthetic: boolean
}
export interface Geo extends FeatureCollection<Geometry, { value: number | string; name?: string; n?: number; before?: number; after?: number; far?: number[]; pupils?: number; places?: number; _c?: string }> {
  scale: string; unit: string; title: string; max?: number; steps?: number[]; ends?: [number, number][]; kinds?: string[]; sites?: Geometry[]; category?: string
}
export interface Statement { text: string; kind: string; metrics: string[]; run_id: string }
export interface Run {
  id: string; kind: string; title: string; status: Job['status']; params: Record<string, unknown>; error_code: string | null; error: string | null; duration_ms: number | null; created_at: string; created_by: string | null; job_id: string | null
  scenario: { id: string; name: string; version: number; version_id: string; draft: boolean } | null; area: string | null
  result?: { area: { m2: number; name: string | null; outline: Geometry }; tables: Table[]; metrics: Metric[]; assumptions: { code: string; text: string }[]; limitations: { code: string; text: string }[]; completeness: { key: string; share: number; label: string }[] }
  geo?: Geo | null; sources?: Source[]; method?: { title: string; question: string; method: string; version: string }; statements?: Statement[]
}
export interface Analysis { kind: string; group: string; version: string; title: string; question: string; method: string }
export interface Area { id: string; name: string; bbox: BBox; area_m2: number }
export type AreaSpec = { type: 'workspace' } | { type: 'feature'; id: string } | { type: 'polygon'; geometry: Geometry; name?: string }
export interface Hit { id: string; name: string | null; category: string; kind: string | null; dataset: string; point: [number, number]; bbox: BBox }
export interface Measures { lon: number; lat: number; area_m2?: number; perimeter_m?: number; length_m?: number }
export interface MapObject {
  id: string; name: string | null; category: string; kind: string | null; source_ref: string | null; origin: string; props: Record<string, unknown>; geometry_type: string; measures: Measures; geometry: Geometry; created_at: string; created_by: string | null
  dataset: { id: string; name: string; provider: string | null; source_url: string | null; license: string | null; attribution: string | null; scale_note: string | null; limitations: string | null; synthetic: boolean }
  version: { id: string; number: number; observed_on: string | null; imported_at: string; current: boolean }
}
export interface Warning { code: string; count?: number }
export interface Change {
  id: string; key: string; op: 'add' | 'modify' | 'remove'; category: string; kind: string | null; name: string | null; props: { levels: string | null; note: string | null }; target_id: string | null; geometry: Geometry | null; measures: Measures | null; warnings: Warning[]
  original: { name: string | null; kind: string | null; category: string; props: { levels: string | null; note: string | null }; geometry: Geometry; measures: Measures } | null
  created_at: string; created_by: string | null; updated_at: string | null; updated_by: string | null; state: string; shape: string
}
export type PlanStatus = 'draft' | 'review' | 'approved' | 'archived'
export interface Step { action: string; name: string | null; category: string | null }
export interface PlanEvent { id: number; action: string; user: string | null; version: number | null; name: string | null; category: string | null; op: string | null; fields: string[]; undone: boolean; data: Record<string, unknown>; created_at: string }
export interface PlanHead { scenario_id: string; name: string; status: PlanStatus; version_id: string; number: number; draft: boolean; note: string | null }
export interface PlanDifference { left: PlanHead; right: PlanHead; same: number; different: { left: Change; right: Change; fields: string[] }[]; only_left: Change[]; only_right: Change[] }
export interface ScenarioVersion { id: string; number: number; note: string | null; draft: boolean; saved_at: string | null; saved_by: string | null; changes: number }
export interface Scenario { id: string; name: string; description: string | null; status: PlanStatus; revision: number; created_at: string; updated_at: string; created_by: string | null; copied_from: string | null; versions: ScenarioVersion[] }
export interface ScenarioDetail extends Scenario { current: VersionDetail; undo: Step | null; redo: Step | null }
export interface VersionDetail { id: string; scenario_id: string; number: number; note: string | null; draft: boolean; saved_at: string | null; changes: Change[]; before: FeatureCollection; missing_targets: number; baseline: { dataset: string; version: number; observed_on: string | null }[] }
export interface Activity { id: number; action: string; user: string | null; subject_type: string | null; subject_id: string | null; data: Record<string, unknown>; created_at: string }
export interface Report {
  id: string; kind: string; title: string; locale: string; status: Job['status']; error: string | null; created_at: string; created_by: string | null; job_id: string | null; progress: number | null; step: string | null; summary: string[]; area: string | null
}
export interface ReportView {
  title: string; workspace: string; area: string; area_size: string; generated: string; scenario: { name: string; version: number } | null; scenario_text: string | null; summary: string[]; w: Record<string, string>
  sections: { title: string; question: string; method: string; method_version: string; run_id: string | null; charts: { title: string; rows: { label: string; text: string; share: number }[] }[]; metrics: { label: string; value: string; kind: string }[]; tables: { title: string; columns: { label: string; number: boolean }[]; rows: string[][] }[]; map: { svg: string; legend: [string, string][]; title: string } | null; assumptions: string[]; completeness: string[] }[]
  limitations: string[]; skipped: string[]; sources: { name: string; version: number; provider: string; date: string; license: string; url: string; attribution: string; objects: string; synthetic: boolean }[]
}
export interface Evidence {
  intent: string; provider: string; model: string | null; fallback_reason: string | null; interpretation: boolean; next?: string[]
  claims: { text: string; kind: string; run_id: string; analysis: string }[]
  runs: { id: string; kind: string; title: string; method: string; method_version: string; area: string | null; area_type: string; hypothetical: boolean; limitations: string[]; assumptions: string[]; completeness: { label: string; share: number }[] }[]
  sources: { dataset_id: string; dataset: string; provider: string | null; date: string | null; license?: string | null; url?: string | null }[]
  tools: { tool: string; arguments: Record<string, unknown>; ok: boolean; error_code: string | null; run_id: string | null }[]
}
export interface ChatMessage { id: string; role: 'user' | 'assistant'; text: string; evidence: Evidence | null; created_at: string }
export interface Conversation { id: string; title: string; created_at: string; updated_at: string }
export interface Comment { id: string; subject_type: string; subject_id: string; body: string; author: string | null; mine: boolean; created_at: string }
export interface Member { user_id: string; name: string; email?: string; role: Role; you: boolean; since?: string; own_role?: Role | null; two_step?: boolean | null; access?: boolean; fixed?: boolean }
