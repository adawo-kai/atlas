'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useDatasets, useRuns, useScenarios, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { AreaSpec, List, Report } from '@/lib/types'
import { PageHead } from '../shell'
import { AreaPicker, FACILITIES } from '../workbench'
import { Button, Dialog, Empty, ErrorNote, Input, JobPill, Load, Progress, Select } from '../ui'

const KINDS = ['service_gaps', 'schools', 'city_overview', 'district', 'facility_access', 'mobility', 'green_space', 'building_density', 'districts', 'scenario', 'plans', 'history', 'data_quality', 'custom'] as const

function NewReport({ onClose }: { onClose: () => void }) {
  const t = useTranslations()
  const f = useFormat()
  const router = useRouter()
  const ws = useWorkspace().data!
  const [kind, setKind] = useState<string>('service_gaps')
  const [title, setTitle] = useState('')
  const [locale, setLocale] = useState(f.locale)
  const [area, setArea] = useState<AreaSpec>({ type: 'workspace' })
  const [minutes, setMinutes] = useState('10')
  const [category, setCategory] = useState('park')
  const [scenario, setScenario] = useState('')
  const [other, setOther] = useState('')
  const [dataset, setDataset] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const scenarios = useScenarios()
  const datasets = useDatasets()
  const runs = useRuns('limit=50&status=succeeded')
  const versions = (scenarios.data?.items ?? []).flatMap((s) => s.versions.filter((v) => v.changes > 0).map((v) => [v.id, `${s.name}, ${t('data.versionN', { n: v.number })}${v.draft ? `, ${t('scenario.draft')}` : ''}`] as [string, string]))
  const dated = (datasets.data?.items ?? []).filter((d) => new Set(d.versions.map((v) => v.observed_on).filter(Boolean)).size > 1)
  const first = scenario || versions[0]?.[0], rest = versions.filter(([id]) => id !== first), second = rest.some(([id]) => id === other) ? other : rest[0]?.[0]
  const create = useWrite<void, Report>((_, b) => {
    const body: Record<string, unknown> = { kind, locale, title: title.trim() || null }
    if (kind === 'custom') body.run_ids = chosen
    else if (kind === 'data_quality') { /* always about every dataset in use */ }
    else if (kind === 'plans') Object.assign(body, { scenario_version_id: first, other: second, minutes: Number(minutes) })
    else if (kind === 'scenario') { body.scenario_version_id = scenario || versions[0]?.[0]; body.minutes = Number(minutes) } else {
      body.area = area
      if (kind === 'history') {
        const d = dated.find((x) => x.id === dataset) ?? dated[0]
        const v = d.versions.filter((x) => x.observed_on).sort((x, y) => x.observed_on!.localeCompare(y.observed_on!))
        Object.assign(body, { dataset_id: d.id, from_version: v[0].id, to_version: v.at(-1)!.id })
      } else if (!['building_density'].includes(kind)) body.minutes = Number(minutes)
      if (kind === 'facility_access') body.category = category
    }
    return api(`${b}/reports`, { body })
  }, ['reports', 'jobs'], (r) => router.push(`/w/${ws.id}/reports/${r.id}`))
  const ready = kind === 'custom' ? chosen.length > 0 : kind === 'scenario' ? versions.length > 0 : kind === 'plans' ? versions.length > 1 : kind === 'history' ? dated.length > 0 : kind !== 'district' || area.type !== 'workspace'
  return (
    <Dialog title={t('report.new')} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
        <Select label={t('report.kind')} hint={t(`report.about_${kind}`)} options={KINDS.map((k) => [k, t(`report.${k}`)])} value={kind} onChange={(e) => setKind(e.target.value)} />
        {!['scenario', 'plans', 'data_quality', 'custom'].includes(kind) && <AreaPicker value={area} onChange={setArea} />}
        {kind === 'district' && area.type === 'workspace' && <p className="small muted">{t('report.chooseArea')}</p>}
        {kind === 'scenario' && (versions.length ? <Select label={t('copilot.scenario')} options={versions} value={scenario || versions[0][0]} onChange={(e) => setScenario(e.target.value)} /> : <p className="note">{t('report.noScenario')}</p>)}
        {kind === 'plans' && (versions.length > 1 ? <><Select label={t('report.firstPlan')} options={versions} value={first} onChange={(e) => setScenario(e.target.value)} /><Select label={t('report.secondPlan')} options={rest} value={second} onChange={(e) => setOther(e.target.value)} /></> : <p className="note">{t('report.noPlans')}</p>)}
        {kind === 'history' && (dated.length ? <Select label={t('data.dataset')} options={dated.map((d) => [d.id, d.name])} value={dataset || dated[0].id} onChange={(e) => setDataset(e.target.value)} hint={t('report.historyHint')} /> : <p className="note">{t('history.noVersions')}</p>)}
        {kind === 'facility_access' && <Select label={t('form.service')} options={FACILITIES.map((c) => [c, t(`category.${c}`)])} value={category} onChange={(e) => setCategory(e.target.value)} />}
        {!['history', 'custom', 'building_density', 'data_quality'].includes(kind) && <Input label={t('form.minutes')} type="number" min={3} max={45} required value={minutes} onChange={(e) => setMinutes(e.target.value)} />}
        {kind === 'custom' && (
          <fieldset className="field"><legend style={{ fontWeight: 500, marginBottom: 6 }}>{t('report.runs')}</legend>
            <div style={{ maxHeight: 240, overflow: 'auto' }}>{runs.data?.items.length ? runs.data.items.map((r) => <label key={r.id} className="check"><input type="checkbox" checked={chosen.includes(r.id)} disabled={!chosen.includes(r.id) && chosen.length >= 12} onChange={(e) => setChosen(e.target.checked ? [...chosen, r.id] : chosen.filter((x) => x !== r.id))} /><span>{r.title}{r.scenario ? `: ${r.scenario.name}` : r.area ? `, ${r.area}` : ''} <span className="muted small">{f.time(r.created_at)}</span></span></label>) : <p className="muted">{t('result.none')}</p>}</div>
          </fieldset>
        )}
        <Input label={t('report.title')} hint={t('report.titleHint')} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        <Select label={t('report.language')} options={[['en', 'English'], ['ru', 'Русский']]} value={locale} onChange={(e) => setLocale(e.target.value)} />
        <ErrorNote error={create.error} />
        <div className="foot"><Button onClick={onClose}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={!ready || create.isPending}>{t('report.create')}</Button></div>
      </form>
    </Dialog>
  )
}

export function Reports() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const ws = useWorkspace().data!
  const [creating, setCreating] = useState(false)
  const list = useWs<List<Report>>('/reports?limit=100', { every: (d) => (d?.items.some((r) => r.status === 'queued' || r.status === 'running') ? 1500 : false) })
  const button = can('report.write') && <Button tone="primary" icon="plus" onClick={() => setCreating(true)}>{t('report.new')}</Button>
  return (
    <div className="page">
      <PageHead title={t('nav.reports')} text={t('report.text')}>{button}</PageHead>
      <Load of={list} height={280}>
        {(d) => d.items.length ? (
          <div className="table">
            <table>
              <thead><tr><th scope="col">{t('report.title')}</th><th scope="col">{t('report.kind')}</th><th scope="col">{t('jobs.state')}</th><th scope="col">{t('scenario.author')}</th><th scope="col">{t('report.created')}</th></tr></thead>
              <tbody>{d.items.map((r) => <tr key={r.id}><td><Link className="link" href={`/w/${ws.id}/reports/${r.id}`}>{r.title}</Link>{r.summary[0] && <div className="small muted" style={{ maxWidth: 560 }}>{r.summary[0]}</div>}</td><td>{t(`report.${r.kind}`)}</td><td style={{ minWidth: 110 }}>{r.status === 'running' ? <Progress value={r.progress ?? 10} label={t('status.running')} /> : <JobPill status={r.status} />}</td><td>{r.created_by ?? '–'}</td><td style={{ whiteSpace: 'nowrap' }}>{f.time(r.created_at)}</td></tr>)}</tbody>
            </table>
          </div>
        ) : <Empty title={t('report.none')} action={button}>{t('report.noneText')}</Empty>}
      </Load>
      {creating && <NewReport onClose={() => setCreating(false)} />}
    </div>
  )
}
