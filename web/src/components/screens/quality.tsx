'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { useState } from 'react'
import { api, download, query } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useDatasets, useErrorText, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Job, List, QualityDetail, QualityFinding, QualityHead, QualityRow } from '@/lib/types'
import { PageHead } from '../shell'
import { Button, Confirm, Empty, ErrorNote, JobPill, Load, Pill, Progress, useToast } from '../ui'

const working = (status: string | undefined) => status === 'queued' || status === 'running'
const GROUPS = ['geometry', 'position', 'duplicates', 'identity', 'attributes', 'source']

function Severity({ of }: { of: QualityFinding['severity'] }) {
  const t = useTranslations()
  return <Pill tone={of === 'error' ? 'negative' : of === 'warning' ? 'warning' : ''}>{t(`quality.${of}`)}</Pill>
}

/** All datasets with their last check. */
export function QualityOverview() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const ws = useWorkspace().data!
  const datasets = useDatasets()
  // An import that ends while the page is open brings a dataset or a version this list does not know yet.
  const behind = (d: { items: QualityRow[] }) => datasets.data?.items.some((x) => {
    const row = d.items.find((y) => y.id === x.id)
    return working(x.job?.status) || (x.active_version_id !== null && (!row || (!!row.report && !row.outdated && row.report.version_id !== x.active_version_id)))
  })
  const list = useWs<{ items: QualityRow[] }>('/quality', { every: (d) => (d && (behind(d) || d.items.some((x) => working(x.report?.status))) ? 1200 : false) })
  const check = useWrite<string[] | undefined>((dataset_ids, b) => api(`${b}/quality`, { body: { dataset_ids } }), ['quality', 'jobs'])
  const busy = list.data?.items.some((x) => working(x.report?.status))
  return (
    <section className="stack">
      <div className="row between wrap"><p className="muted" style={{ maxWidth: '70ch' }}>{t('quality.text')}</p>{can('analysis.run') && !!list.data?.items.length && <Button onClick={() => check.mutate(undefined)} disabled={check.isPending || busy}>{busy ? t('quality.checking') : t('quality.checkAll')}</Button>}</div>
      <ErrorNote error={check.error} />
      <Load of={list} height={320}>
        {(d) => d.items.length ? (
          <div className="table">
            <table data-testid="quality">
              <thead><tr><th scope="col">{t('data.dataset')}</th><th scope="col">{t('quality.checked')}</th><th scope="col" className="right">{t('quality.clean')}</th><th scope="col" className="right">{t('quality.errors')}</th><th scope="col" className="right">{t('quality.warnings')}</th><th scope="col"><span className="vh">{t('common.more')}</span></th></tr></thead>
              <tbody>
                {d.items.map((x) => {
                  const r = x.report
                  return (
                    <tr key={x.id}>
                      <td>{r?.status === 'succeeded' ? <Link className="link" href={`/w/${ws.id}/data/quality/${r.id}`}>{x.name}</Link> : x.name}</td>
                      <td>{!r ? <span className="muted">{t('quality.never')}</span> : working(r.status) ? <span role="status">{t('quality.checking')}</span> : r.status === 'failed' ? <JobPill status="failed" /> : <>{f.time(r.created_at)}<div className="small muted">{t('data.versionN', { n: r.version ?? 0 })}</div>{x.outdated && <Pill tone="warning">{t('quality.outdated')}</Pill>}</>}</td>
                      <td className="right">{r?.clean_share != null ? f.quantity(r.clean_share, 'pct') : '–'}</td>
                      <td className="right">{r?.errors != null ? <span className={r.errors ? 'down' : ''}>{f.number(r.errors)}</span> : '–'}</td>
                      <td className="right">{r?.warnings != null ? f.number(r.warnings) : '–'}</td>
                      <td className="right">{can('analysis.run') && !working(r?.status) && <button className="link" disabled={check.isPending} onClick={() => check.mutate([x.id])}>{t('quality.check')}</button>}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty title={t('overview.noData')}>{t('overview.noDataText')}</Empty>}
      </Load>
    </section>
  )
}

interface Found { feature_id: string | null; name: string | null; category: string | null; source_ref: string | null; detail: string | null; at: [number, number] | null }

function Found({ report, finding }: { report: string; finding: QualityFinding }) {
  const t = useTranslations()
  const f = useFormat()
  const ws = useWorkspace().data!
  const [offset, setOffset] = useState(0)
  const rows = useWs<List<Found>>(`/quality/${report}/issues${query({ code: finding.code, limit: 10, offset })}`)
  return (
    <Load of={rows} height={120}>
      {(r) => (
        <div className="stack tight">
          <div className="table"><table className="compact"><thead><tr><th scope="col">{t('common.name')}</th><th scope="col">{t('object.category')}</th><th scope="col">{t('object.sourceIdShort')}</th><th scope="col"><span className="vh">{t('quality.onMap')}</span></th></tr></thead><tbody>
            {r.items.map((x, i) => <tr key={x.feature_id ?? i}><td>{x.name ?? <span className="muted">{t('object.unnamed')}</span>}</td><td>{x.category && t(`category.${x.category}`)}</td><td className="mono">{x.source_ref ?? '–'}</td><td className="right">{x.feature_id && x.at && <Link className="link" href={`/w/${ws.id}/map${query({ object: x.feature_id })}`}>{t('quality.onMap')}</Link>}</td></tr>)}
          </tbody></table></div>
          {r.total > r.limit && <div className="row between"><span className="small muted">{t('common.range', { from: r.offset + 1, to: Math.min(r.offset + r.limit, r.total), total: f.number(r.total) })}</span><div className="row"><Button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 10))}>{t('common.back')}</Button><Button disabled={offset + 10 >= r.total} onClick={() => setOffset(offset + 10)}>{t('common.next')}</Button></div></div>}
          {finding.count > finding.stored && <p className="small muted">{t('quality.firstOnly', { n: f.number(finding.stored) })}</p>}
        </div>
      )}
    </Load>
  )
}

function Finding({ report, finding, before }: { report: string; finding: QualityFinding; before: number | null }) {
  const t = useTranslations()
  const f = useFormat()
  const [open, setOpen] = useState(false)
  const change = before === null ? 0 : finding.count - before
  return (
    <li className="stack tight" data-code={finding.code}>
      <div className="row between top"><strong>{finding.title}</strong><span className="row"><Severity of={finding.severity} /></span></div>
      <p className="muted" style={{ maxWidth: '75ch' }}>{finding.why}</p>
      {(finding.stored > 0 || finding.group !== 'source' || finding.count > 1) && <p className="small">{t('data.objects', { n: finding.count })}{finding.share !== null && <> · {f.quantity(finding.share, 'pct')}</>}{change !== 0 && <> · <span className={change > 0 ? 'down' : 'up'}>{t(change > 0 ? 'quality.more' : 'quality.fewer', { n: f.number(Math.abs(change)) })}</span></>}</p>}
      {finding.stored > 0 && <div><button className="link" aria-expanded={open} onClick={() => setOpen((x) => !x)}>{t(open ? 'quality.hide' : 'quality.show')}</button></div>}
      {open && <Found report={report} finding={finding} />}
    </li>
  )
}

/** Corrections the person may choose. They become a new version; the checked version stays. */
function Correct({ r }: { r: QualityDetail }) {
  const t = useTranslations()
  const f = useFormat()
  const say = useToast()
  const possible = r.summary!.issues.filter((x) => x.fix)
  const [chosen, setChosen] = useState<string[]>([])
  const [asking, setAsking] = useState(false)
  const run = useWrite<void, Job>((_, b) => api(`${b}/quality/${r.id}/correct`, { body: { codes: chosen } }), ['quality', 'jobs'], () => { setAsking(false); say(t('quality.started')) })
  if (!possible.length) return null
  return (
    <section className="panel stack">
      <h2>{t('quality.correct')}</h2>
      <p className="muted" style={{ maxWidth: '75ch' }}>{t('quality.correctText')}</p>
      <div className="stack tight">{possible.map((x) => <label key={x.code} className="check"><input type="checkbox" checked={chosen.includes(x.code)} onChange={(e) => setChosen((c) => (e.target.checked ? [...c, x.code] : c.filter((y) => y !== x.code)))} /><span>{x.title}: {f.number(x.count)}<br /><span className="small muted">{x.correction}</span></span></label>)}</div>
      <div><Button tone="primary" disabled={!chosen.length} onClick={() => setAsking(true)}>{t('quality.make')}</Button></div>
      {asking && <Confirm title={t('quality.make')} text={<>{t('quality.makeText')}{r.drafts_affected > 0 && <><br /><br />{t('quality.drafts', { n: r.drafts_affected })}</>}</>} action={t('quality.make')} pending={run.isPending} error={run.error} onConfirm={() => run.mutate()} onClose={() => setAsking(false)} />}
    </section>
  )
}

function History({ rows, current }: { rows: QualityHead[]; current: string }) {
  const t = useTranslations()
  const f = useFormat()
  const ws = useWorkspace().data!
  return (
    <section className="stack">
      <h2>{t('quality.history')}</h2>
      <div className="table"><table className="compact">
        <thead><tr><th scope="col">{t('quality.checked')}</th><th scope="col">{t('quality.version')}</th><th scope="col" className="right">{t('data.count')}</th><th scope="col" className="right">{t('quality.clean')}</th><th scope="col" className="right">{t('quality.errors')}</th><th scope="col" className="right">{t('quality.warnings')}</th></tr></thead>
        <tbody>{rows.map((x) => <tr key={x.id} aria-current={x.id === current || undefined}><td>{x.id === current || x.status !== 'succeeded' ? f.time(x.created_at) : <Link className="link" href={`/w/${ws.id}/data/quality/${x.id}`}>{f.time(x.created_at)}</Link>}{x.status !== 'succeeded' && <> <JobPill status={x.status} /></>}</td><td>{x.version}</td><td className="right">{x.objects === null ? '–' : f.number(x.objects)}</td><td className="right">{x.clean_share === null ? '–' : f.quantity(x.clean_share, 'pct')}</td><td className="right">{x.errors === null ? '–' : f.number(x.errors)}</td><td className="right">{x.warnings === null ? '–' : f.number(x.warnings)}</td></tr>)}</tbody>
      </table></div>
    </section>
  )
}

export function QualityReportPage() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const say = useToast()
  const text = useErrorText()
  const router = useRouter()
  const ws = useWorkspace().data!
  const { report: id } = useParams<{ report: string }>()
  const report = useWs<QualityDetail>(`/quality/${id}`, { every: (d) => (d && (working(d.status) || working(d.correction?.status) || d.history.some((x) => working(x.status))) ? 1200 : false) })
  const check = useWrite<string, { started: string[] }>((dataset, b) => api(`${b}/quality`, { body: { dataset_ids: [dataset] } }), ['quality', 'jobs'], (x) => { if (x.started[0]) router.push(`/w/${ws.id}/data/quality/${x.started[0]}`) })
  const pct = (x: number | null) => (x === null ? '–' : f.quantity(x, 'pct'))
  return (
    <div className="page">
      <Load of={report} height={500}>
        {(r) => {
          const s = r.summary
          const newest = r.history[0]
          return (
            <>
              <PageHead title={r.dataset} text={t('quality.about', { n: r.version ?? 0, date: f.time(r.created_at) })}>
                {s && <Button icon="download" onClick={() => void download(`/workspaces/${ws.id}/quality/${id}/export`, 'atlas-quality.csv').catch((e) => say(text(e), true))}>CSV</Button>}
                {can('analysis.run') && <Button onClick={() => check.mutate(r.dataset_id)} disabled={check.isPending || r.history.some((x) => working(x.status))}>{t('quality.check')}</Button>}
              </PageHead>
              <ErrorNote error={check.error} />
              {working(r.status) && <div className="panel" role="status">{t('quality.checking')}</div>}
              {r.status === 'failed' && <div className="note negative" role="alert">{r.error}</div>}
              {working(r.correction?.status) && <div className="panel stack tight" role="status"><span>{t('quality.making')}</span><Progress value={r.correction!.progress} label={t('status.running')} /></div>}
              {r.correction?.status === 'failed' && !r.outdated && <div className="note negative" role="alert">{t('quality.makeFailed')} {t.has(`errors.${r.correction.error_code}`) ? t(`errors.${r.correction.error_code}`) : r.correction.error}</div>}
              {r.outdated && <div className="note" role="status">{t('quality.outdatedText')} {newest.id !== id && newest.status === 'succeeded' && <Link className="link" href={`/w/${ws.id}/data/quality/${newest.id}`}>{t('quality.newest')}</Link>}</div>}
              {s && (
                <>
                  <dl className="kpis">
                    <div className="kpi"><dt>{t('quality.clean')}</dt><dd>{pct(r.clean_share)}</dd><p>{t('quality.cleanOf', { n: f.number(r.clean ?? 0), total: f.number(r.objects ?? 0) })}</p></div>
                    <div className="kpi"><dt>{t('quality.errors')}</dt><dd>{f.number(r.errors ?? 0)}</dd><p>{t('quality.errorsText')}</p></div>
                    <div className="kpi"><dt>{t('quality.warnings')}</dt><dd>{f.number(r.warnings ?? 0)}</dd><p>{t('quality.warningsText')}</p></div>
                    <div className="kpi"><dt>{t('quality.extent')}</dt><dd>{pct(s.facts.extent_share)}</dd><p>{t('quality.extentText')}</p></div>
                  </dl>
                  {!s.issues.length && <p className="finding">{t('quality.nothing')}</p>}
                  {can('data.edit') && !r.outdated && !working(r.correction?.status) && <Correct r={r} />}
                  {GROUPS.filter((g) => s.issues.some((x) => x.group === g)).map((g) => (
                    <section key={g} className="panel stack">
                      <h2>{t(`quality.group_${g}`)}</h2>
                      <ul className="list">{s.issues.filter((x) => x.group === g).map((x) => <Finding key={x.code} report={id} finding={x} before={r.previous ? r.previous.issues[x.code] ?? 0 : null} />)}</ul>
                    </section>
                  ))}
                  <section className="stack">
                    <h2>{t('quality.filled')}</h2>
                    <div className="table"><table className="compact">
                      <thead><tr><th scope="col">{t('object.category')}</th><th scope="col" className="right">{t('data.count')}</th><th scope="col" className="right">{t('quality.withName')}</th><th scope="col" className="right">{t('quality.withKind')}</th><th scope="col" className="right">{t('quality.withRef')}</th></tr></thead>
                      <tbody>{s.categories.map((c) => <tr key={c.category}><td>{t(`category.${c.category}`)}</td><td className="right">{f.number(c.count)}</td><td className="right">{pct(c.named)}</td><td className="right">{pct(c.typed)}</td><td className="right">{pct(c.identified)}</td></tr>)}</tbody>
                    </table></div>
                  </section>
                </>
              )}
              {r.history.length > 1 && <History rows={r.history} current={id} />}
              <p><Link className="link" href={`/w/${ws.id}/data/${r.dataset_id}`}>{t('quality.toDataset')}</Link></p>
            </>
          )
        }}
      </Load>
    </div>
  )
}
