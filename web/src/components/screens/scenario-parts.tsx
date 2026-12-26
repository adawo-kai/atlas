'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { useMemo, useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { bboxOf, unite } from '@/lib/geo'
import { useCan, useLayers, useRuns, useScenarios, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { BBox, Change, List, PlanDifference, PlanEvent, PlanHead, PlanStatus, Run, VersionDetail } from '@/lib/types'
import { CityMap } from '../map'
import { RunView } from '../result'
import { PageHead } from '../shell'
import { Facilities } from '../workbench'
import { Button, Empty, ErrorNote, Input, Load, Pill, Select } from '../ui'

export const STATUSES: PlanStatus[] = ['draft', 'review', 'approved', 'archived']
const TONES = { draft: '', review: 'warning', approved: 'positive', archived: '' } as const

export function StatusPill({ status, always = false }: { status: PlanStatus; always?: boolean }) {
  const t = useTranslations()
  return status === 'draft' && !always ? null : <Pill tone={TONES[status]}>{t(`planstatus.${status}`)}</Pill>
}

/** What a change does to an object that exists: every value before and after. */
export function ChangeFacts({ c }: { c: Change }) {
  const t = useTranslations()
  const f = useFormat()
  const o = c.original
  if (c.op !== 'modify' || !o) return null
  const none = t('common.empty')
  const size = (m: Change['measures']) => (m?.area_m2 !== undefined ? f.quantity(m.area_m2, 'm2') : m?.length_m !== undefined ? f.quantity(m.length_m, 'm') : null)
  const rows: [string, string, string][] = []
  if (c.name && c.name !== o.name) rows.push([t('common.name'), o.name ?? none, c.name])
  if (c.props.levels && c.props.levels !== o.props.levels) rows.push([t('scenario.levels'), o.props.levels ?? none, c.props.levels])
  if (c.kind && c.kind !== o.kind) rows.push([t('scenario.kind'), o.kind ?? none, c.kind])
  if (c.geometry && size(c.measures) && size(c.measures) !== size(o.measures)) rows.push([t('scenario.size'), size(o.measures) ?? none, size(c.measures)!])
  return rows.length ? <ul className="small muted" style={{ listStyle: 'none', padding: 0 }}>{rows.map(([k, a, b]) => <li key={k}>{k}: {`${a} → ${b}`}</li>)}</ul> : null
}

const FIELD = { name: 'common.name', kind: 'scenario.kind', geometry: 'planlog.shape', shape: 'planlog.shape', levels: 'scenario.levels', note: 'scenario.reason', props: 'planlog.attributes', op: 'planlog.op', category: 'planlog.category', target_id: 'planlog.target' } as Record<string, string>

export function PlanHistory({ id }: { id: string }) {
  const t = useTranslations()
  const f = useFormat()
  const [limit, setLimit] = useState(50)
  const log = useWs<List<PlanEvent>>(`/scenarios/${id}/history?limit=${limit}`)
  return (
    <section className="stack" aria-label={t('planlog.title')} style={{ maxWidth: 760 }}>
      <p className="muted">{t('planlog.text')}</p>
      <Load of={log} height={240}>
        {(d) => !d.items.length ? <p className="muted">{t('planlog.none')}</p> : (
          <>
            <ul className="list" data-testid="plan-history">
              {d.items.map((e) => (
                <li key={e.id} className="row between top">
                  <div>
                    <strong style={{ fontWeight: 500 }}>{e.user ?? t('activity.system')}</strong> {t.has(`planlog.${e.action}`) ? t(`planlog.${e.action}`) : e.action}
                    {(e.name ?? e.category) && <> <span className="muted">{e.name ?? t(`category.${e.category!}`)}</span></>}
                    {typeof e.data.now === 'string' && e.action === 'status' && <> <span className="muted">{t(`planstatus.${e.data.now as PlanStatus}`)}</span></>}
                    <div className="small muted">{[e.version !== null && t('data.versionN', { n: e.version }), e.fields.length > 0 && [...new Set(e.fields.map((k) => (FIELD[k] ? t(FIELD[k]) : k)))].join(', '), e.undone && t('planlog.isUndone')].filter(Boolean).join(' · ')}</div>
                  </div>
                  <time className="small muted" style={{ whiteSpace: 'nowrap' }} dateTime={e.created_at}>{f.time(e.created_at)}</time>
                </li>
              ))}
            </ul>
            {d.total > d.items.length && limit < 200 && <div><Button onClick={() => setLimit(200)}>{t('common.showMore')}</Button></div>}
          </>
        )}
      </Load>
    </section>
  )
}

const title = (h: PlanHead, version: string) => `${h.name}, ${version}`

function Side({ items, head }: { items: Change[]; head: string }) {
  const t = useTranslations()
  return (
    <section className="panel stack tight"><h2>{head}</h2>
      {items.length ? <ul className="list">{items.map((c) => <li key={c.id}>{c.name ?? t(`category.${c.category}`)}<div className="small muted">{t(`scenario.op_${c.op}`)} · {t(`category.${c.category}`)}</div></li>)}</ul> : <p className="muted">{t('plans.nothing')}</p>}
    </section>
  )
}

/** A single small house still needs its street around it: at least about 700 m across. */
function roomy(b: BBox | null | undefined): BBox | null {
  if (!b) return null
  const x = (b[0] + b[2]) / 2, y = (b[1] + b[3]) / 2, w = Math.max((b[2] - b[0]) * 0.6, 0.0045), h = Math.max((b[3] - b[1]) * 0.6, 0.003)
  return [x - w, y - h, x + w, y + h]
}

/** Two scenarios, or two versions of one: what differs in the drawing and what differs in the figures. */
export function PlansCompare() {
  const t = useTranslations()
  const can = useCan()
  const router = useRouter()
  const ws = useWorkspace().data!
  const asked = useSearchParams()
  const all = useScenarios()
  const layers = useLayers()
  const versions = (all.data?.items ?? []).flatMap((s) => s.versions.map((v) => ({ id: v.id, label: `${s.name}, ${t('data.versionN', { n: v.number })}${v.draft ? `, ${t('scenario.draft')}` : ''}` })))
  const left = asked.get('left') ?? '', right = asked.get('right') ?? ''
  const go = (l: string, r: string) => router.replace(`/w/${ws.id}/scenarios/compare?left=${l}&right=${r}`)
  const ready = !!left && !!right && left !== right
  const plan = useWs<PlanDifference>(ready ? `/scenarios/compare?left=${left}&right=${right}` : null)
  const runs = useRuns(`kind=plans_comparison&scenario_version_id=${right || '00000000-0000-0000-0000-000000000000'}&limit=20`)
  const [minutes, setMinutes] = useState('10')
  const [categories, setCategories] = useState<string[]>(['school', 'healthcare', 'park', 'transit_stop'])
  const start = useWrite<void, Run>((_, b) => api(`${b}/analyses`, { body: { kind: 'plans_comparison', scenario_version_id: right, params: { other: left, minutes: Number(minutes), categories } } }), ['analyses', 'jobs'])
  const run = runs.data?.items.find((r) => r.params.other === left)
  // A draft goes on changing after a calculation.
  const outdated = !!run && (all.data?.items ?? []).some((s) => s.versions.some((v) => v.draft && (v.id === left || v.id === right)) && Date.parse(s.updated_at) > Date.parse(run.created_at))
  const quiet = useMemo(() => (layers.data?.items ?? []).filter((l) => l.version_id).map((l) => ({ ...l, visible: ['building', 'road', 'park', 'water', 'boundary'].includes(l.category ?? ''), opacity: 0.6, filter: null })), [layers.data])
  const d = plan.data
  const names = d && ([d.left, d.right].map((h) => title(h, t('data.versionN', { n: h.number }))) as [string, string])
  const one = useWs<VersionDetail>(d ? `/scenarios/${d.left.scenario_id}/versions/${d.left.version_id}` : null), two = useWs<VersionDetail>(d ? `/scenarios/${d.right.scenario_id}/versions/${d.right.version_id}` : null)
  const maps = names && one.data && two.data && ([[names[0], one.data], [names[1], two.data]] as [string, VersionDetail][])
  // Both maps look at the same place, otherwise they cannot be compared by eye.
  const place = d && roomy(unite([...d.only_left, ...d.only_right, ...d.different.flatMap((x) => [x.left, x.right])].map((c) => bboxOf(c.geometry ?? c.original?.geometry))))
  return (
    <div className="page">
      <PageHead title={t('plans.title')} text={t('plans.text')}><Link className="btn" href={`/w/${ws.id}/scenarios`}>{t('common.back')}</Link></PageHead>
      <div className="row wrap">
        <Select label={t('plans.first')} value={left} onChange={(e) => go(e.target.value, right)} options={[['', t('plans.choose')], ...versions.map((v) => [v.id, v.label] as [string, string])]} />
        <Select label={t('plans.second')} value={right} onChange={(e) => go(left, e.target.value)} options={[['', t('plans.choose')], ...versions.map((v) => [v.id, v.label] as [string, string])]} />
      </div>
      {!ready ? <Empty title={t('plans.choose')}>{t('plans.hint')}</Empty> : (
        <Load of={plan} height={320}>
          {(p) => (
            <div className="stack" style={{ gap: 24 }} data-testid="plans">
              <p className="finding"><strong>{t('plans.found', { n: p.different.length + p.only_left.length + p.only_right.length })}</strong> {t('plans.same', { n: p.same })}</p>
              {maps && <div className="cols">{maps.map(([label, v]) => <figure key={label} className="stack tight"><figcaption>{label}</figcaption><div className="framed" style={{ height: 320 }}><CityMap workspace={ws.id} bbox={place ?? ws.bbox} layers={quiet} label={t('map.of', { name: label })} changes={v.changes} before={v.before} /></div></figure>)}</div>}
              <div className="cols"><Side items={p.only_left} head={t('plans.only', { name: names![0] })} /><Side items={p.only_right} head={t('plans.only', { name: names![1] })} /></div>
              {p.different.length > 0 && <section className="panel stack tight"><h2>{t('plans.both')}</h2><ul className="list">{p.different.map((x) => <li key={x.left.id}>{x.right.name ?? x.left.name ?? t(`category.${x.left.category}`)}<div className="small muted">{t('plans.fields', { what: [...new Set(x.fields.map((k) => t(FIELD[k] ?? 'planlog.attributes')))].join(', ').toLowerCase() })}</div></li>)}</ul></section>}
              <div className="cols form">
                <form className="panel stack" onSubmit={(e) => { e.preventDefault(); start.mutate() }}>
                  <div><h2>{t('plans.figures')}</h2><p className="muted" style={{ marginTop: 4 }}>{t('plans.figuresText')}</p></div>
                  <Input label={t('form.minutes')} type="number" min={3} max={45} required value={minutes} onChange={(e) => setMinutes(e.target.value)} />
                  <Facilities value={categories} onChange={setCategories} />
                  <ErrorNote error={start.error} />
                  {can('analysis.run') && <Button type="submit" tone="primary" disabled={!categories.length || start.isPending}>{t('compare.run')}</Button>}
                </form>
                <div className="stack">{outdated && <p className="note warning">{t('compare.outdated')}</p>}{run ? <RunView id={run.id} /> : <Empty title={t('compare.none')}>{t('compare.noneText')}</Empty>}</div>
              </div>
            </div>
          )}
        </Load>
      )}
    </div>
  )
}
