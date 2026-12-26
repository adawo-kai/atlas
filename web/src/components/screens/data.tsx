'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useState, type FormEvent } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useDatasets, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Dataset, Job, List } from '@/lib/types'
import { PageHead } from '../shell'
import { QualityOverview } from './quality'
import { Button, Dialog, Empty, ErrorNote, Input, JobPill, Load, Pill, Progress, Select, Tabs } from '../ui'

export const FILE_TYPES = '.geojson,.json,.csv,.kml,.zip,.gpkg'
const CATEGORIES = ['auto', 'building', 'road', 'path', 'park', 'green', 'water', 'landuse', 'transit_stop', 'school', 'healthcare', 'public_facility', 'public_space', 'boundary', 'tree', 'population', 'transit_route', 'custom']

export function Upload({ dataset, onClose }: { dataset?: Dataset; onClose: () => void }) {
  const t = useTranslations()
  const [more, setMore] = useState(false)
  const send = useWrite<FormData, { dataset_id: string; job: Job }>((form, b) => api(dataset ? `${b}/datasets/${dataset.id}/versions` : `${b}/datasets/import`, { form }), ['datasets', 'jobs', 'overview'], onClose)
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    if (form.get('is_synthetic')) form.set('is_synthetic', 'true')
    send.mutate(form)
  }
  return (
    <Dialog title={dataset ? t('data.newVersion', { name: dataset.name }) : t('data.add')} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Input label={t('data.file')} name="file" type="file" accept={FILE_TYPES} required hint={t('data.fileHint')} />
        {!dataset && <Input label={t('common.name')} name="name" maxLength={160} hint={t('data.nameHint')} />}
        <Input label={t('data.observed')} name="observed_on" type="date" hint={t('data.observedHint')} />
        {!dataset && (
          <>
            <Input label={t('data.provider')} name="provider" maxLength={200} />
            <Input label={t('data.license')} name="license" maxLength={200} hint={t('data.licenseHint')} />
          </>
        )}
        <button type="button" className="link" aria-expanded={more} onClick={() => setMore((x) => !x)}>{t('data.more')}</button>
        <div className="stack" hidden={!more}>
          <Select label={t('object.category')} name="category" hint={t('data.categoryHint')} options={CATEGORIES.map((c) => [c, c === 'auto' ? t('data.auto') : t(`category.${c}`)])} />
          <Input label={t('data.srid')} name="srid" inputMode="numeric" pattern="[0-9]{4,6}" placeholder="4326" hint={t('data.sridHint')} />
          {!dataset && (
            <>
              <Input label={t('data.url')} name="source_url" type="url" maxLength={500} />
              <Input label={t('data.attribution')} name="attribution" maxLength={300} />
              <Input label={t('common.description')} name="description" maxLength={4000} />
              <label className="check"><input type="checkbox" name="is_synthetic" />{t('data.isSynthetic')}</label>
            </>
          )}
        </div>
        <ErrorNote error={send.error} />
        <div className="foot"><Button onClick={onClose}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={send.isPending}>{send.isPending ? t('data.sending') : t('data.upload')}</Button></div>
      </form>
    </Dialog>
  )
}

export function JobErrors({ job }: { job: Job }) {
  const t = useTranslations()
  const errors = useWs<List<{ row: number | null; code: string; detail: string | null; severity: string }>>(`/jobs/${job.id}/errors?limit=100`)
  return (
    <Load of={errors} height={80}>
      {(e) => e.items.length ? <div className="table"><table className="compact"><thead><tr><th scope="col">{t('data.row')}</th><th scope="col">{t('data.problem')}</th><th scope="col">{t('data.detail')}</th></tr></thead><tbody>{e.items.map((x, i) => <tr key={i}><td className="num">{x.row ?? '–'}</td><td>{t.has(`problem.${x.code}`) ? t(`problem.${x.code}`) : x.code}</td><td className="muted">{x.detail ?? ''}</td></tr>)}</tbody></table>{e.total > e.items.length && <p className="muted small">{t('data.moreProblems', { n: e.total - e.items.length })}</p>}</div> : <p className="muted">{t('data.noProblems')}</p>}
    </Load>
  )
}

function Jobs() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const jobs = useWs<List<Job>>('/jobs?limit=50', { every: (d) => (d?.items.some((j) => j.status === 'queued' || j.status === 'running') ? 1200 : false) })
  const [open, setOpen] = useState<Job | null>(null)
  const retry = useWrite<string>((id, b) => api(`${b}/jobs/${id}/retry`, { method: 'POST' }), ['jobs', 'datasets'])
  return (
    <Load of={jobs} height={240}>
      {(d) => d.items.length ? (
        <>
          <ErrorNote error={retry.error} />
          <div className="table">
            <table>
              <thead><tr><th scope="col">{t('jobs.what')}</th><th scope="col">{t('jobs.state')}</th><th scope="col">{t('jobs.by')}</th><th scope="col">{t('jobs.started')}</th><th scope="col" className="right">{t('jobs.took')}</th><th scope="col"><span className="vh">{t('common.more')}</span></th></tr></thead>
              <tbody>
                {d.items.map((j) => (
                  <tr key={j.id}>
                    <td>{t(`jobs.${j.kind}`)}<div className="small muted">{j.kind === 'analysis' ? (t.has(`analysis.${j.name}`) ? t(`analysis.${j.name}`) : '') : j.file_name ?? j.name}</div>{j.error && <div className="small down">{t.has(`errors.${j.error_code}`) ? t(`errors.${j.error_code}`) : j.error}</div>}</td>
                    <td style={{ minWidth: 120 }}>{j.status === 'running' ? <Progress value={j.progress} label={t('status.running')} /> : <JobPill status={j.status} />}</td>
                    <td>{j.user ?? '–'}</td><td>{f.time(j.created_at)}</td>
                    <td className="right">{j.finished_at && j.started_at ? t('jobs.seconds', { n: f.number((Date.parse(j.finished_at) - Date.parse(j.started_at)) / 1000, 1) }) : '–'}</td>
                    <td className="right"><div className="row" style={{ justifyContent: 'flex-end' }}>{j.kind === 'import' && j.finished_at && <button className="link" onClick={() => setOpen(j)}>{t('data.problems')}</button>}{j.can_retry && can('data.edit') && <button className="link" onClick={() => retry.mutate(j.id)}>{t('common.retry')}</button>}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {open && <Dialog title={open.file_name ?? t('data.problems')} onClose={() => setOpen(null)} wide><JobErrors job={open} /></Dialog>}
        </>
      ) : <Empty title={t('jobs.none')} />}
    </Load>
  )
}

export function DataCenter() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const ws = useWorkspace().data!
  const datasets = useDatasets()
  const [tab, setTab] = useState<'catalog' | 'quality' | 'jobs'>(useSearchParams().get('tab') === 'quality' ? 'quality' : 'catalog')
  const [adding, setAdding] = useState(false)
  return (
    <div className="page">
      <PageHead title={t('nav.data')} text={t('data.text')}>{can('data.edit') && <Button tone="primary" icon="plus" onClick={() => setAdding(true)}>{t('data.add')}</Button>}</PageHead>
      <Tabs label={t('nav.data')} value={tab} onChange={setTab} items={[['catalog', t('data.catalog')], ['quality', t('quality.title')], ['jobs', t('data.jobs')]]} />
      {tab === 'jobs' ? <Jobs /> : tab === 'quality' ? <QualityOverview /> : (
        <Load of={datasets} height={400}>
          {(d) => d.items.length ? (
            <div className="table">
              <table>
                <thead><tr><th scope="col">{t('data.dataset')}</th><th scope="col">{t('data.provider')}</th><th scope="col">{t('data.observed')}</th><th scope="col" className="right">{t('data.count')}</th><th scope="col">{t('data.license')}</th><th scope="col">{t('jobs.state')}</th></tr></thead>
                <tbody>
                  {d.items.map((x) => {
                    const v = x.versions.find((y) => y.active)
                    const working = x.job && (x.job.status === 'queued' || x.job.status === 'running')
                    return (
                      <tr key={x.id}>
                        <td><Link className="link" href={`/w/${ws.id}/data/${x.id}`}>{x.name}</Link>{x.is_synthetic && <> <Pill tone="warning">{t('data.synthetic')}</Pill></>}{x.description && <div className="small muted">{x.description}</div>}</td>
                        <td>{x.provider ?? <span className="muted">{t('data.notStated')}</span>}</td>
                        <td style={{ whiteSpace: 'nowrap' }}>{v?.observed_on ? f.day(v.observed_on) : <span className="muted">{t('data.notStated')}</span>}{x.versions.length > 1 && <div className="small muted">{t('data.versionsN', { n: x.versions.length })}</div>}</td>
                        <td className="right">{v ? f.number(v.feature_count) : '–'}{!!v?.rejected_count && <div className="small down">{t('data.rejectedN', { n: v.rejected_count })}</div>}</td>
                        <td>{x.license ?? <span className="muted">{t('data.notStated')}</span>}</td>
                        <td style={{ minWidth: 110 }}>{working ? <Progress value={x.job!.progress} label={t('status.running')} /> : v ? <Pill tone="positive">{t('data.ready')}</Pill> : <Pill tone="negative">{t('status.failed')}</Pill>}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : <Empty title={t('overview.noData')} action={can('data.edit') && <Button tone="primary" onClick={() => setAdding(true)}>{t('data.add')}</Button>}>{t('overview.noDataText')}</Empty>}
        </Load>
      )}
      {adding && <Upload onClose={() => setAdding(false)} />}
    </div>
  )
}
