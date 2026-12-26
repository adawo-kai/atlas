'use client'
import type { Geometry } from 'geojson'
import { useTranslations } from 'next-intl'
import { useParams, useRouter } from 'next/navigation'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { bboxOf, unite } from '@/lib/geo'
import { useCan, useErrorText, useLayers, useRuns, useSeen, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Change, MapObject, PlanStatus, Run, Scenario, ScenarioDetail, VersionDetail } from '@/lib/types'
import { Comments } from '../comments'
import { CityMap, type DrawMode, type MapHandle } from '../map'
import { RunView } from '../result'
import { ChangeFacts, PlanHistory, STATUSES, StatusPill } from './scenario-parts'
import { Facilities } from '../workbench'
import { Button, Confirm, Dialog, Empty, ErrorNote, Input, Load, Menu, Pill, Select, Tabs, useToast } from '../ui'

const SHAPE: Record<string, DrawMode> = { building: 'polygon', park: 'polygon', green: 'polygon', water: 'polygon', landuse: 'polygon', public_space: 'polygon', road: 'line', transit_route: 'line', path: 'line', transit_stop: 'point', tree: 'point', school: 'point', healthcare: 'point', public_facility: 'point' }
const TONE = { add: 'positive', modify: 'warning', remove: 'negative' } as const
/** An object of one's own kind may have any shape, so the shape is chosen together with it. */
const FREE: DrawMode[] = ['polygon', 'line', 'point']
const drawnAs = (g: Geometry | null | undefined): DrawMode => (g?.type.includes('Polygon') ? 'polygon' : g?.type.includes('Line') ? 'line' : 'point')
interface Draft { op: 'add' | 'modify'; category: string; geometry: Geometry | null; target?: MapObject; change?: Change }

function ChangeForm({ draft, onClose, onSaved, onRedraw }: { draft: Draft; onClose: () => void; onSaved: (c: Change) => void; onRedraw: () => void }) {
  const t = useTranslations()
  const { id } = useParams<{ id: string }>()
  const old = draft.change
  const save = useWrite<Record<string, unknown>, { change: Change }>(
    (body, b) => old ? api(`${b}/scenarios/${id}/changes/${old.id}`, { method: 'PATCH', body }) : api(`${b}/scenarios/${id}/changes`, { body: { op: draft.op, category: draft.category, target_id: draft.target?.id ?? null, ...body } }),
    ['scenarios'], (r) => onSaved(r.change),
  )
  const seen = useSeen(old ? { name: old.name, kind: old.kind, levels: old.props.levels, note: old.props.note, shape: old.shape } : {})
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const text = (k: string) => String(form.get(k) ?? '').trim() || null
    const body = { name: text('name'), kind: text('kind') ?? old?.kind ?? draft.target?.kind ?? null, props: { levels: text('levels') ? Number(text('levels')) : null, note: text('note') }, ...(draft.geometry ? { geometry: draft.geometry } : {}) }
    save.mutate(old ? seen.edit(body, ['name', 'kind', 'levels', 'note', ...(draft.geometry ? ['shape'] : [])]) : body, { onError: seen.failed })
  }
  const levels = old?.props.levels ?? (draft.target?.props['building:levels'] as string | undefined) ?? ''
  return (
    <Dialog title={t(`scenario.form_${old ? 'edit' : draft.op}`, { what: t(`category.${draft.category}`) })} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Input label={t('common.name')} name="name" maxLength={300} defaultValue={old?.name ?? draft.target?.name ?? ''} />
        {draft.category === 'building' && <Input label={t('scenario.levels')} name="levels" type="number" min={1} max={200} step={1} defaultValue={levels} />}
        {draft.category === 'landuse' && <Select label={t('scenario.use')} name="kind" defaultValue={old?.kind ?? draft.target?.kind ?? 'residential'} options={['residential', 'commercial', 'retail', 'industrial', 'construction'].map((k) => [k, t(`kinds.${k}`)])} />}
        {draft.category === 'custom' && <Input label={t('scenario.kind')} hint={t('scenario.kindHint')} name="kind" maxLength={80} defaultValue={old?.kind ?? draft.target?.kind ?? ''} />}
        <Input label={t('scenario.reason')} hint={t('scenario.reasonHint')} name="note" maxLength={1000} defaultValue={old?.props.note ?? ''} />
        {(old || draft.op === 'modify') && <div><Button icon="pen" onClick={onRedraw}>{t(draft.geometry && !old ? 'scenario.redrawn' : 'scenario.redraw')}</Button></div>}
        <ErrorNote error={save.error} />
        <div className="foot"><Button onClick={onClose}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div>
      </form>
    </Dialog>
  )
}

function Rename({ s, onClose }: { s: Scenario; onClose: () => void }) {
  const t = useTranslations()
  const seen = useSeen({ name: s.name, description: s.description })
  const rename = useWrite<Record<string, unknown>>((body, b) => api(`${b}/scenarios/${s.id}`, { method: 'PATCH', body }), ['scenarios', 'activity'], onClose)
  return (
    <Dialog title={t('scenario.rename')} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); const form = new FormData(e.currentTarget); rename.mutate(seen.edit({ name: String(form.get('name')).trim(), description: String(form.get('description') ?? '').trim() || null }), { onError: seen.failed }) }}>
        <Input label={t('common.name')} name="name" required maxLength={160} defaultValue={s.name} autoFocus />
        <Input label={t('scenario.goal')} name="description" maxLength={4000} defaultValue={s.description ?? ''} />
        <ErrorNote error={rename.error} />
        <div className="foot"><Button onClick={onClose}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={rename.isPending}>{t('common.save')}</Button></div>
      </form>
    </Dialog>
  )
}

function ChangeRow({ c, editable, onEdit, onShow, onRemove }: { c: Change; editable: boolean; onEdit: () => void; onShow: () => void; onRemove: () => void }) {
  const t = useTranslations()
  const f = useFormat()
  const size = c.measures?.area_m2 !== undefined ? f.quantity(c.measures.area_m2, 'm2') : c.measures?.length_m !== undefined ? f.quantity(c.measures.length_m, 'm') : null
  return (
    <li className="stack tight">
      <div className="row between top">
        <button className="link" onClick={onShow}>{c.name ?? t(`category.${c.category}`)}</button>
        {editable && <Menu label={t('scenario.changeActions')} icon="more" align="right">{(close) => <>{c.op !== 'remove' && <button className="item" onClick={() => { close(); onEdit() }}>{t('common.edit')}</button>}<button className="item down" onClick={() => { close(); onRemove() }}>{t('scenario.undoChange')}</button></>}</Menu>}
      </div>
      <div className="row wrap small muted"><Pill tone={TONE[c.op]}>{t(`scenario.op_${c.op}`)}</Pill>{t(`category.${c.category}`)}{size && ` · ${size}`}{c.op !== 'modify' && c.props.levels && ` · ${t('scenario.levelsN', { n: c.props.levels })}`}</div>
      <ChangeFacts c={c} />
      {c.props.note && <p className="small muted">{c.props.note}</p>}
      {c.warnings.map((w) => <p key={w.code} className="note warning small">{t.has(`warning.${w.code}`) ? t(`warning.${w.code}`, { n: w.count ?? 0 }) : w.code}</p>)}
      {c.created_by && <p className="small muted">{c.updated_by && c.updated_at ? `${c.updated_by}, ${f.time(c.updated_at)}` : `${c.created_by}, ${f.time(c.created_at)}`}</p>}
    </li>
  )
}

function Comparison({ scenario, version }: { scenario: ScenarioDetail; version: VersionDetail }) {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const runs = useRuns(`kind=scenario_comparison&scenario_version_id=${version.id}&limit=10`)
  const [minutes, setMinutes] = useState('10')
  const [categories, setCategories] = useState<string[]>(['school', 'healthcare', 'park', 'transit_stop'])
  const [chosen, setChosen] = useState<string | null>(null)
  const start = useWrite<void, Run>((_, b) => api(`${b}/analyses`, { body: { kind: 'scenario_comparison', scenario_version_id: version.id, params: { minutes: Number(minutes), categories } } }), ['analyses', 'jobs'], (r) => setChosen(r.id))
  const items = runs.data?.items ?? []
  const id = chosen ?? items[0]?.id ?? null
  // A draft can change after a calculation, so an old result must not pass for a result of the present draft.
  const last = items.find((r) => r.id === id)
  const outdated = version.draft && last && Date.parse(scenario.updated_at) > Date.parse(last.created_at)
  return (
    <div className="page">
      <div className="cols form">
        <form className="panel stack" onSubmit={(e) => { e.preventDefault(); start.mutate() }}>
          <div><h2>{t('compare.title')}</h2><p className="muted" style={{ marginTop: 4 }}>{t('compare.text')}</p></div>
          <Input label={t('form.minutes')} type="number" min={3} max={45} required value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          <Facilities value={categories} onChange={setCategories} />
          <ErrorNote error={start.error} />
          {can('analysis.run') && <Button type="submit" tone="primary" disabled={!version.changes.length || !categories.length || start.isPending}>{t('compare.run')}</Button>}
          {items.length > 1 && <Select label={t('result.earlier')} value={id ?? ''} onChange={(e) => setChosen(e.target.value)} options={items.map((r) => [r.id, `${f.time(r.created_at)}, ${r.params.minutes} ${t('units.min')}`])} />}
        </form>
        <div className="stack">
          {outdated && <p className="note warning">{t('compare.outdated')}</p>}
          {id ? <RunView id={id} changes={version.changes} /> : <Empty title={t('compare.none')}>{version.changes.length ? t('compare.noneText') : t('scenario.empty')}</Empty>}
        </div>
      </div>
    </div>
  )
}

export function ScenarioEditor() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const say = useToast()
  const text = useErrorText()
  const router = useRouter()
  const { id } = useParams<{ id: string }>()
  const ws = useWorkspace().data!
  const scenario = useWs<ScenarioDetail>(`/scenarios/${id}`)
  const layers = useLayers()
  const [versionId, setVersionId] = useState<string | null>(null)
  const older = useWs<VersionDetail>(versionId && versionId !== scenario.data?.current.id ? `/scenarios/${id}/versions/${versionId}` : null)
  const [tab, setTab] = useState<'map' | 'compare' | 'history' | 'talk'>('map')
  const [tool, setTool] = useState<{ op: 'add'; category: string; shape: DrawMode } | { op: 'modify' | 'remove' } | { op: 'redraw'; draft: Draft } | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [dialog, setDialog] = useState<'save' | 'copy' | 'delete' | 'rename' | null>(null)
  const [note, setNote] = useState('')
  const [panel, setPanel] = useState(false)
  const handle = useRef<MapHandle | null>(null)
  const visible = useMemo(() => (layers.data?.items ?? []).filter((l) => l.version_id).map((l) => ({ ...l, visible: ['building', 'road', 'path', 'park', 'green', 'water', 'transit_stop', 'school', 'healthcare', 'boundary'].includes(l.category ?? ''), opacity: l.category === 'green' ? 0.5 : 0.85, filter: null })), [layers.data])
  const fail = (e: unknown) => say(text(e), true)
  const refresh = ['scenarios', 'activity']
  const remove = useWrite<string>((target_id, b) => api(`${b}/scenarios/${id}/changes`, { body: { op: 'remove', target_id } }), refresh)
  const drop = useWrite<Change>((c, b) => api(`${b}/scenarios/${id}/changes/${c.id}?state=${c.state}`, { method: 'DELETE' }), refresh)
  const step = useWrite<'undo' | 'redo'>((way, b) => api(`${b}/scenarios/${id}/${way}`, { body: { revision: scenario.data!.revision } }), refresh)
  const status = useWrite<PlanStatus>((to, b) => api(`${b}/scenarios/${id}`, { method: 'PATCH', body: { status: to, was: { status: scenario.data!.status } } }), refresh)
  const save = useWrite<void>((_, b) => api(`${b}/scenarios/${id}/save`, { body: { note: note.trim() || null, revision: scenario.data!.revision } }), refresh, () => { setDialog(null); setNote(''); setVersionId(null); say(t('scenario.savedToast')) })
  const restore = useWrite<string>((v, b) => api(`${b}/scenarios/${id}/restore/${v}`, { body: { revision: scenario.data!.revision } }), refresh, () => { setVersionId(null); say(t('scenario.restored')) })
  const copy = useWrite<string, Scenario>((name, b) => api(`${b}/scenarios/${id}/duplicate`, { body: { name, version_id: versionId } }), refresh, (s) => { setDialog(null); router.push(`/w/${ws.id}/scenarios/${s.id}`) })
  const erase = useWrite<void>((_, b) => api(`${b}/scenarios/${id}?revision=${scenario.data!.revision}`, { method: 'DELETE' }), refresh, () => router.replace(`/w/${ws.id}/scenarios`))
  const load = useWrite<string, MapObject>((target, b) => api(`${b}/features/${target}`), [], (o) => { setDraft({ op: 'modify', category: o.category, geometry: null, target: o }); setTool(null) })

  const live = scenario.data
  const free = !!live && can('scenario.edit') && (!versionId || versionId === live.current.id) && !['approved', 'archived'].includes(live.status)
  const back = free && live.undo ? () => step.mutate('undo', { onError: fail }) : null
  const again = free && live.redo ? () => step.mutate('redo', { onError: fail }) : null
  const keys = useRef<(e: KeyboardEvent) => void>(() => {})
  useEffect(() => {
    keys.current = (e) => {
      if (tab !== 'map' || draft || dialog || tool || step.isPending || !(e.ctrlKey || e.metaKey) || e.altKey) return
      if (e.target instanceof HTMLElement && e.target.closest('input, textarea, select, dialog')) return // there the browser has its own undo
      const go = e.code === 'KeyY' || (e.code === 'KeyZ' && e.shiftKey) ? again : e.code === 'KeyZ' ? back : null
      if (go) { e.preventDefault(); go() }
    }
  })
  useEffect(() => { const on = (e: KeyboardEvent) => keys.current(e); window.addEventListener('keydown', on); return () => window.removeEventListener('keydown', on) }, [])

  if (!scenario.data) return <div className="page"><Load of={scenario} height={500}>{() => null}</Load></div>
  const s = scenario.data
  const version = versionId && versionId !== s.current.id ? older.data ?? s.current : s.current
  const newest = version.id === s.current.id
  const locked = s.status === 'approved' || s.status === 'archived'
  const editable = can('scenario.edit') && newest && !locked
  const stepText = (way: 'undo' | 'redo') => { const x = s[way]; return x ? `${t(`scenario.${way}`)}: ${t.has(`planlog.${x.action}`) ? t(`planlog.${x.action}`) : x.action}${x.name ?? x.category ? ` (${x.name ?? t(`category.${x.category!}`)})` : ''}` : t(`scenario.${way}`) }
  const mode: DrawMode | null = tool?.op === 'add' ? tool.shape : tool?.op === 'redraw' ? SHAPE[tool.draft.category] ?? drawnAs(tool.draft.change?.geometry ?? tool.draft.target?.geometry) : null
  const show = (c: Change) => { const target = c.geometry ?? version.before.features.find((x) => x.properties?.id === c.target_id)?.geometry; const b = bboxOf(target); if (b) handle.current?.fit(b) }
  const start = (op: 'modify' | 'remove') => setTool((x) => (x?.op === op ? null : { op }))
  return (
    <div style={{ display: 'grid', gridTemplate: 'auto minmax(0, 1fr) / minmax(0, 1fr)', height: '100%' }}>
      <header style={{ padding: '16px var(--pad) 0' }}>
        <div className="head">
          <div style={{ minWidth: 0 }}><h1>{s.name} <StatusPill status={s.status} /></h1>{s.description && <p className="clip" title={s.description} style={{ maxWidth: 720 }}>{s.description}</p>}</div>
          <div className="row wrap">
            <Select label="" aria-label={t('scenario.version')} value={version.id} onChange={(e) => { setVersionId(e.target.value); setTool(null) }} options={s.versions.map((v) => [v.id, `${t('data.versionN', { n: v.number })}${v.draft ? `, ${t('scenario.draft')}` : v.note ? `, ${v.note}` : ''}`])} />
            {!newest && can('scenario.edit') && !locked && <Button disabled={restore.isPending} onClick={() => restore.mutate(version.id, { onError: fail })}>{t('scenario.restore')}</Button>}
            {editable && version.draft && <Button tone="primary" icon="save" disabled={!version.changes.length} onClick={() => setDialog('save')}>{t('scenario.saveVersion')}</Button>}
            {can('scenario.edit') && <Menu label={t('common.more')} icon="more" align="right">{(close) => <>{(['rename', 'copy', 'delete'] as const).filter((x) => x !== 'rename' || !locked).map((x) => <button key={x} className={`item ${x === 'delete' ? 'down' : ''}`} onClick={() => { close(); setDialog(x) }}>{t(`scenario.${x}`)}</button>)}{STATUSES.filter((x) => x !== s.status && (can('scenario.approve') || (x !== 'approved' && s.status !== 'approved'))).map((x) => <button key={x} className="item" onClick={() => { close(); status.mutate(x, { onError: fail }) }}>{t(`planstatus.to_${x}`)}</button>)}</>}</Menu>}
          </div>
        </div>
        <Tabs label={s.name} value={tab} onChange={setTab} items={[['map', t('scenario.editor')], ['compare', t('compare.tab')], ['history', t('planlog.title')], ['talk', t('comments.title')]]} />
      </header>
      {tab === 'compare' ? <div style={{ overflow: 'auto' }}><Comparison key={version.id} scenario={s} version={version} /></div> : tab === 'history' ? <div style={{ overflow: 'auto' }}><div className="page"><PlanHistory id={id} /></div></div> : tab === 'talk' ? <div style={{ overflow: 'auto' }}><div className="page"><Comments type="scenario" id={id} /></div></div> : (
        <div className="explorer">
          <aside className={panel ? 'open' : ''} aria-label={t('scenario.changes')}>
            <div className="stack">
              <div className="row between"><h2>{t('scenario.changesN', { n: version.changes.length })}</h2><span className="phone-only"><Button icon="close" tone="quiet" aria-label={t('common.close')} onClick={() => setPanel(false)} /></span></div>
              {version.draft && <p className="small muted">{t('scenario.draftText')}</p>}
              {locked && <p className="note">{t('scenario.locked')}</p>}
              {version.missing_targets > 0 && <p className="note warning">{t('scenario.missing', { n: version.missing_targets })}</p>}
              {version.changes.length ? <ul className="list">{version.changes.map((c) => <ChangeRow key={c.id} c={c} editable={editable} onShow={() => show(c)} onEdit={() => setDraft({ op: 'modify', category: c.category, geometry: null, change: c })} onRemove={() => drop.mutate(c, { onError: fail })} />)}</ul> : <p className="muted">{t('scenario.empty')}</p>}
              {version.changes.length > 0 && <Button onClick={() => setTab('compare')}>{t('compare.go')}</Button>}
              {!version.draft && <p className="small muted">{t('scenario.savedBy', { name: s.versions.find((v) => v.id === version.id)?.saved_by ?? '–', date: f.time(version.saved_at) })}</p>}
              {version.baseline.length > 0 && <details className="small"><summary>{t('scenario.baseline')}</summary><ul className="bullets muted">{version.baseline.map((x) => <li key={x.dataset}>{x.dataset}, {t('data.versionN', { n: x.version })}{x.observed_on && `, ${t('data.asOf', { date: f.day(x.observed_on) })}`}</li>)}</ul></details>}
            </div>
          </aside>
          <div className="mapcol">
            <div className="tools" role="toolbar" aria-label={t('scenario.editor')}>
              <span className="phone-only"><Button icon="layers" aria-label={t('scenario.changes')} onClick={() => setPanel((x) => !x)} /></span>
              {editable ? (
                <>
                  <Menu label={t('scenario.add')} icon="plus" text={t('scenario.add')}>{(close) => Object.keys(SHAPE).map((c) => <button key={c} className="item" onClick={() => { close(); setTool({ op: 'add', category: c, shape: SHAPE[c] }) }}>{t(`category.${c}`)}</button>).concat(FREE.map((g) => <button key={g} className="item" onClick={() => { close(); setTool({ op: 'add', category: 'custom', shape: g }) }}>{t(`scenario.free_${g}`)}</button>))}</Menu>
                  <Button icon="pen" tone="quiet" aria-pressed={tool?.op === 'modify'} onClick={() => start('modify')}>{t('scenario.modify')}</Button>
                  <Button icon="trash" tone="quiet" aria-pressed={tool?.op === 'remove'} onClick={() => start('remove')}>{t('scenario.remove')}</Button>
                  <Button icon="undo" tone="quiet" aria-label={t('scenario.undo')} title={stepText('undo')} disabled={!back || step.isPending} onClick={() => back?.()} />
                  <Button icon="redo" tone="quiet" aria-label={t('scenario.redo')} title={stepText('redo')} disabled={!again || step.isPending} onClick={() => again?.()} />
                  {tool && <Button icon="close" tone="quiet" onClick={() => setTool(null)}>{t('common.cancel')}</Button>}
                  <span className="muted small" role="status">{tool?.op === 'modify' ? t('scenario.pickModify') : tool?.op === 'remove' ? t('scenario.pickRemove') : ''}</span>
                </>
              ) : <span className="muted small">{!newest ? t('scenario.oldVersion') : locked ? t('scenario.locked') : t('common.readOnly')}</span>}
              {version.changes.length > 0 && <Button icon="target" tone="quiet" onClick={() => { const b = unite([...version.changes.map((c) => bboxOf(c.geometry)), ...version.before.features.map((x) => bboxOf(x.geometry))]); if (b) handle.current?.fit(b, 16) }}>{t('scenario.showAll')}</Button>}
            </div>
            <CityMap workspace={ws.id} bbox={ws.bbox} layers={visible} label={t('map.of', { name: s.name })} handle={handle} changes={version.changes} before={version.before} draw={mode} coords
              hint={mode && mode !== 'point' && tool?.op === 'add' ? t('scenario.drawHint', { what: t(`category.${tool.category}`) }) : undefined}
              onDraw={(g) => { if (!g) return setTool(null); if (tool?.op === 'add') setDraft({ op: 'add', category: tool.category, geometry: g }); else if (tool?.op === 'redraw') setDraft({ ...tool.draft, geometry: g }); setTool(null) }}
              onPick={tool?.op === 'modify' || tool?.op === 'remove' ? (hits) => {
                const hit = hits.find((h) => !['boundary'].includes(h.category))
                if (!hit) return
                if (tool.op === 'modify') load.mutate(hit.id, { onError: fail })
                else remove.mutate(hit.id, { onError: fail })
              } : undefined} />
          </div>
        </div>
      )}
      {draft && <ChangeForm key={draft.geometry ? 'drawn' : 'plain'} draft={draft} onClose={() => setDraft(null)} onSaved={(c) => { setDraft(null); if (c.warnings.length) say(t('scenario.hasWarnings', { n: c.warnings.length })) }} onRedraw={() => { setTool({ op: 'redraw', draft }); setDraft(null) }} />}
      {dialog === 'save' && <Dialog title={t('scenario.saveVersion')} onClose={() => setDialog(null)}><form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate() }}><p className="muted">{t('scenario.saveText')}</p><Input label={t('scenario.saveNote')} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} autoFocus /><ErrorNote error={save.error} /><div className="foot"><Button onClick={() => setDialog(null)}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div></form></Dialog>}
      {dialog === 'rename' && <Rename s={s} onClose={() => setDialog(null)} />}
      {dialog === 'copy' && (
        <Dialog title={t('scenario.copy')} onClose={() => setDialog(null)}>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); copy.mutate(String(new FormData(e.currentTarget).get('name')).trim()) }}>
            <Input label={t('common.name')} name="name" required maxLength={160} defaultValue={t('scenario.copyOf', { name: s.name })} autoFocus />
            <ErrorNote error={copy.error} />
            <div className="foot"><Button onClick={() => setDialog(null)}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={copy.isPending}>{t('common.save')}</Button></div>
          </form>
        </Dialog>
      )}
      {dialog === 'delete' && <Confirm title={t('scenario.delete')} text={t('scenario.deleteText')} match={s.name} action={t('common.delete')} pending={erase.isPending} error={erase.error} onConfirm={() => erase.mutate()} onClose={() => setDialog(null)} />}
    </div>
  )
}
