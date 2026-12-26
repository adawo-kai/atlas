'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { useState, type FormEvent } from 'react'
import { api, download, query } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useErrorText, useSeen, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Dataset, List } from '@/lib/types'
import { Comments } from '../comments'
import { PageHead } from '../shell'
import { Area, Button, Confirm, Dialog, ErrorNote, Input, Load, Pill, Progress, useToast } from '../ui'
import { JobErrors, Upload } from './data'

type Detail = Dataset & { categories?: { category: string; count: number }[] }
interface Row { id: string; name: string | null; category: string; kind: string | null; source_ref: string | null }

function Edit({ d, onClose }: { d: Dataset; onClose: () => void }) {
  const t = useTranslations()
  const save = useWrite<Record<string, unknown>>((body, b) => api(`${b}/datasets/${d.id}`, { method: 'PATCH', body }), ['datasets', 'layers'], onClose)
  const seen = useSeen(d)
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    save.mutate(seen.edit({ ...Object.fromEntries(['name', 'description', 'provider', 'source_url', 'license', 'attribution', 'scale_note', 'limitations'].map((k) => [k, String(form.get(k) ?? '').trim() || null])), is_synthetic: form.has('is_synthetic') }), { onError: seen.failed })
  }
  return (
    <Dialog title={t('data.edit')} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Input label={t('common.name')} name="name" required maxLength={160} defaultValue={d.name} />
        <Area label={t('common.description')} name="description" maxLength={4000} defaultValue={d.description ?? ''} />
        <Input label={t('data.provider')} name="provider" maxLength={200} defaultValue={d.provider ?? ''} />
        <Input label={t('data.url')} name="source_url" type="url" maxLength={500} defaultValue={d.source_url ?? ''} />
        <Input label={t('data.license')} name="license" maxLength={200} defaultValue={d.license ?? ''} />
        <Input label={t('data.attribution')} name="attribution" maxLength={300} defaultValue={d.attribution ?? ''} />
        <Input label={t('data.scale')} name="scale_note" defaultValue={d.scale_note ?? ''} />
        <Area label={t('data.limits')} name="limitations" defaultValue={d.limitations ?? ''} />
        <label className="check"><input type="checkbox" name="is_synthetic" defaultChecked={d.is_synthetic} />{t('data.isSynthetic')}</label>
        <ErrorNote error={save.error} />
        <div className="foot"><Button onClick={onClose}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div>
      </form>
    </Dialog>
  )
}

function Objects({ d }: { d: Dataset }) {
  const t = useTranslations()
  const f = useFormat()
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const rows = useWs<List<Row>>(`/datasets/${d.id}/features${query({ limit: 20, offset, q: q.trim() })}`)
  return (
    <section className="stack">
      <div className="row between wrap"><h2>{t('data.records')}</h2><input className="input" style={{ width: 240 }} type="search" aria-label={t('map.search')} placeholder={t('map.search')} value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} /></div>
      <Load of={rows} height={300}>
        {(r) => (
          <>
            <div className="table"><table className="compact"><thead><tr><th scope="col">{t('common.name')}</th><th scope="col">{t('object.category')}</th><th scope="col">{t('object.kind')}</th><th scope="col">{t('object.sourceIdShort')}</th></tr></thead><tbody>{r.items.map((x) => <tr key={x.id}><td>{x.name ?? <span className="muted">{t('object.unnamed')}</span>}</td><td>{t(`category.${x.category}`)}</td><td className="muted">{x.kind ?? '–'}</td><td className="mono">{x.source_ref ?? '–'}</td></tr>)}</tbody></table></div>
            <div className="row between"><span className="small muted">{t('common.range', { from: r.total ? r.offset + 1 : 0, to: Math.min(r.offset + r.limit, r.total), total: f.number(r.total) })}</span><div className="row"><Button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 20))}>{t('common.back')}</Button><Button disabled={offset + 20 >= r.total} onClick={() => setOffset(offset + 20)}>{t('common.next')}</Button></div></div>
          </>
        )}
      </Load>
    </section>
  )
}

export function DatasetPage() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const say = useToast()
  const text = useErrorText()
  const router = useRouter()
  const ws = useWorkspace().data!
  const { id } = useParams<{ id: string }>()
  const dataset = useWs<Detail>(`/datasets/${id}`, { every: (d) => (d?.job && ['queued', 'running'].includes(d.job.status) ? 1200 : false) })
  const [open, setOpen] = useState<'edit' | 'delete' | 'version' | null>(null)
  const activate = useWrite<string>((version_id, b) => api(`${b}/datasets/${id}/activate`, { body: { version_id } }), ['datasets', 'layers', 'features', 'areas', 'overview'], () => say(t('data.activated')))
  const remove = useWrite<void>((_, b) => api(`${b}/datasets/${id}`, { method: 'DELETE' }), ['datasets', 'layers', 'overview'], () => router.replace(`/w/${ws.id}/data`))
  return (
    <div className="page">
      <Load of={dataset} height={500}>
        {(d) => {
          const working = d.job && (d.job.status === 'queued' || d.job.status === 'running')
          return (
            <>
              <PageHead title={d.name} text={d.description}>
                {d.active_version_id && <Button icon="download" onClick={() => void download(`/workspaces/${ws.id}/datasets/${id}/export`, 'atlas.geojson').catch((e) => say(text(e), true))}>GeoJSON</Button>}
                {d.active_version_id && <Link className="btn" href={`/w/${ws.id}/data?tab=quality`}>{t('quality.title')}</Link>}
                {can('data.edit') && <Button icon="pen" onClick={() => setOpen('edit')}>{t('common.edit')}</Button>}
                {can('data.edit') && d.origin !== 'manual' && <Button tone="primary" onClick={() => setOpen('version')}>{t('data.addVersion')}</Button>}
              </PageHead>
              {working && <div className="panel stack tight" role="status"><span>{t('data.processing')}</span><Progress value={d.job!.progress} label={t('status.running')} /></div>}
              {d.job?.status === 'failed' && <div className="note negative" role="alert">{t('data.importFailed')} {d.job.error_code && t.has(`errors.${d.job.error_code}`) ? t(`errors.${d.job.error_code}`) : d.job.error}</div>}
              <div className="cols">
                <section className="panel stack">
                  <h2>{t('data.origin')}</h2>
                  <dl className="facts">
                    <dt>{t('data.provider')}</dt><dd>{d.provider ?? t('data.notStated')}</dd>
                    <dt>{t('data.license')}</dt><dd>{d.license ?? t('data.notStated')}</dd>
                    {d.source_url && <><dt>{t('data.url')}</dt><dd><a className="link" href={d.source_url} target="_blank" rel="noreferrer noopener">{d.source_url}</a></dd></>}
                    {d.attribution && <><dt>{t('data.attribution')}</dt><dd>{d.attribution}</dd></>}
                    <dt>{t('data.way')}</dt><dd>{t(d.origin === 'manual' ? 'data.manual' : 'data.imported')}{d.is_synthetic && <> <Pill tone="warning">{t('data.synthetic')}</Pill></>}</dd>
                    {d.scale_note && <><dt>{t('data.scale')}</dt><dd>{d.scale_note}</dd></>}
                    {d.limitations && <><dt>{t('data.limits')}</dt><dd>{d.limitations}</dd></>}
                  </dl>
                </section>
                <section className="panel stack">
                  <h2>{t('data.versions')}</h2>
                  <ul className="list">
                    {d.versions.map((v) => (
                      <li key={v.id} className="stack tight">
                        <div className="row between"><strong>{t('data.versionN', { n: v.number })}{v.observed_on && `, ${f.day(v.observed_on)}`}</strong>{v.active ? <Pill tone="positive">{t('data.inUse')}</Pill> : can('data.edit') && <button className="link" disabled={activate.isPending} onClick={() => activate.mutate(v.id, { onError: (e) => say(text(e), true) })}>{t('data.use')}</button>}</div>
                        <p className="small muted">{[t('data.objects', { n: v.feature_count }), v.rejected_count && t('data.rejectedN', { n: v.rejected_count }), v.repaired_count && t('data.repairedN', { n: v.repaired_count }), v.source_srid && `EPSG:${v.source_srid}`, v.file_name, t('data.importedOn', { date: f.time(v.created_at) })].filter(Boolean).join(' · ')}</p>
                        {v.corrections && <p className="small muted">{t('quality.madeFrom', { n: d.versions.find((x) => x.id === v.made_from)?.number ?? 0 })} {[v.corrections.removed && t('quality.removedN', { n: v.corrections.removed }), v.corrections.moved && t('quality.movedN', { n: v.corrections.moved }), v.corrections.renamed && t('quality.renamedN', { n: v.corrections.renamed })].filter(Boolean).join(', ')}</p>}
                        {v.file_sha256 && <p className="mono muted clip" title={v.file_sha256}>SHA-256 {v.file_sha256}</p>}
                      </li>
                    ))}
                  </ul>
                </section>
              </div>
              {d.job && !working && d.job.kind === 'import' && <details><summary>{t('data.problems')}</summary><JobErrors job={d.job} /></details>}
              {d.active_version_id && <Objects d={d} />}
              <Comments type="dataset" id={id} />
              {can('data.edit') && <div><Button tone="danger" icon="trash" onClick={() => setOpen('delete')}>{t('data.delete')}</Button></div>}
              {open === 'edit' && <Edit d={d} onClose={() => setOpen(null)} />}
              {open === 'version' && <Upload dataset={d} onClose={() => setOpen(null)} />}
              {open === 'delete' && <Confirm title={t('data.delete')} text={t('data.deleteText')} match={d.name} action={t('common.delete')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setOpen(null)} />}
            </>
          )
        }}
      </Load>
    </div>
  )
}
