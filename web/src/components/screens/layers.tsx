'use client'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslations } from 'next-intl'
import { useMemo, useRef, useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useErrorText, useWrite, useWs, useWsId } from '@/lib/hooks'
import { CATEGORY } from '@/lib/scale'
import type { Layer, LayerSet, LayerStyle, List } from '@/lib/types'
import { Button, Confirm, Dialog, ErrorNote, Input, Load, Menu, useToast } from '../ui'

type Part = Partial<Layer>
type Known = Record<string, unknown>

/** The layers as the person sees them, and their edits. An edit is shown at once and sent with the values it was made on, one after another,
 *  so the server can tell a change of the same person from a change of somebody else. */
export function useLayerEdits(server: Layer[] | undefined) {
  const can = useCan()
  const say = useToast()
  const text = useErrorText()
  const client = useQueryClient()
  const ws = useWsId()
  const [local, setLocal] = useState<Record<string, Part>>({})
  const sent = useRef<Record<string, Known>>({})
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const layers = useMemo(() => (server ?? []).map((l) => ({ ...l, ...local[l.id] })), [server, local])
  const read = () => client.invalidateQueries({ queryKey: ['ws', ws, 'layers'] })

  const send = (work: () => Promise<unknown>, failed: () => void) => {
    queue.current = queue.current.then(work).catch(async (e) => { failed(); say(text(e), true); await read() })
  }
  const change = (id: string, p: Part, save = false) => {
    setLocal((x) => ({ ...x, [id]: { ...x[id], ...p } }))
    // People who may not edit the shared map change only what they see themselves.
    if (!save || !can('map.edit')) return
    const at = server?.find((l) => l.id === id) as unknown as Known | undefined
    if (!at) return
    const keys = Object.keys(p)
    send(async () => {
      const before = { ...at, ...sent.current[id] }
      const now = await api<Layer>(`/workspaces/${ws}/layers/${id}`, { method: 'PATCH', body: { ...p, was: Object.fromEntries(keys.map((k) => [k, before[k] ?? null])) } }) as unknown as Known
      sent.current[id] = { ...sent.current[id], ...Object.fromEntries(keys.map((k) => [k, now[k]])), revision: now.revision }
      client.setQueryData<{ items: Layer[] }>(['ws', ws, 'layers'], (d) => d && { items: d.items.map((l) => (l.id === id ? { ...l, ...Object.fromEntries(keys.map((k) => [k, now[k]])), revision: now.revision as number } : l)) })
    }, () => { delete sent.current[id]; setLocal((x) => ({ ...x, [id]: Object.fromEntries(Object.entries(x[id] ?? {}).filter(([k]) => !keys.includes(k))) })) })
  }
  const reorder = (ids: string[]) => {
    const was = layers.map((l) => l.id)
    client.setQueryData<{ items: Layer[] }>(['ws', ws, 'layers'], (d) => d && { items: ids.flatMap((i) => d.items.find((l) => l.id === i) ?? []) })
    send(() => api(`/workspaces/${ws}/layers/order`, { method: 'PUT', body: { ids, was } }), () => {})
  }
  /** Show exactly these layers, only for this person. */
  const show = (visible: string[]) => setLocal((x) => Object.fromEntries(layers.map((l) => [l.id, { ...x[l.id], visible: visible.includes(l.id) }])))
  return { layers, change, reorder, show }
}

const Range = ({ label, min, max, step, value, onChange }: { label: string; min: number; max: number; step: number; value: number; onChange: (v: number, save: boolean) => void }) => (
  <label className="field"><span className="label">{label}</span><input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value), false)} onPointerUp={(e) => onChange(Number(e.currentTarget.value), true)} onKeyUp={(e) => onChange(Number(e.currentTarget.value), true)} /></label>
)

export function LayerSettings({ layer, onChange, onClose, zoom }: { layer: Layer; onChange: (p: Part, save?: boolean) => void; onClose: () => void; zoom: () => number | undefined }) {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const edit = can('map.edit')
  const [name, setName] = useState(layer.name)
  const [about, setAbout] = useState(layer.description ?? '')
  const [search, setSearch] = useState(layer.filter?.name ?? '')
  const [deleting, setDeleting] = useState(false)
  const color = layer.style.color ?? CATEGORY[layer.category ?? 'custom'] ?? CATEGORY.custom
  const style = (p: LayerStyle, save = true) => onChange({ style: { ...layer.style, ...p } }, save)
  const kinds = layer.filter?.kinds ?? []
  const filter = (p: { kinds?: string[]; name?: string }) => { const next = { kinds, name: layer.filter?.name ?? '', ...p }; onChange({ filter: next.kinds.length || next.name ? next : null }, true) }
  const remove = useWrite<void>((_, b) => api(`${b}/layers/${layer.id}?revision=${layer.revision}`, { method: 'DELETE' }), ['layers'], onClose)
  const copy = useWrite<void>((_, b) => api(`${b}/layers/${layer.id}/duplicate`, { body: { name: t('layers.copyOf', { name: layer.name }).slice(0, 120) } }), ['layers'], onClose)
  const named = layer.kinds.filter((k) => k.kind)
  const has = layer.geometry ?? {}
  const range = (p: { min_zoom?: number; max_zoom?: number }) => { const next = { min_zoom: layer.min_zoom, max_zoom: layer.max_zoom, ...p }; if (next.min_zoom < next.max_zoom) onChange(p, true) }
  const now = zoom()
  const limit = (v: string, other: number) => (v === '' ? other : Math.min(24, Math.max(0, Number(v))))
  return (
    <Dialog title={layer.name} onClose={onClose}>
      <div className="stack">
        {edit && <Input label={t('layers.name')} value={name} maxLength={160} onChange={(e) => setName(e.target.value)} onBlur={() => name.trim() && name.trim() !== layer.name && onChange({ name: name.trim() }, true)} />}
        {edit && <Input label={t('common.description')} value={about} maxLength={4000} onChange={(e) => setAbout(e.target.value)} onBlur={() => about.trim() !== (layer.description ?? '') && onChange({ description: about.trim() || null }, true)} />}
        <Range label={t('layers.opacity', { n: Math.round(layer.opacity * 100) })} min={0.1} max={1} step={0.05} value={layer.opacity} onChange={(opacity, save) => onChange({ opacity }, save)} />
        {!layer.run_id && (
          <fieldset className="stack tight"><legend style={{ fontWeight: 500, marginBottom: 6 }}>{t('layers.style')}</legend>
            <label className="check"><input type="color" value={color} onChange={(e) => style({ color: e.target.value }, false)} onBlur={() => style({})} />{t('layers.color')}</label>
            {!!has.polygon && <label className="check"><input type="color" value={layer.style.outline ?? color} onChange={(e) => style({ outline: e.target.value }, false)} onBlur={() => layer.style.outline && style({})} />{t('layers.outline')}</label>}
            {(!!has.line || !!layer.style.outline) && <Range label={t('layers.width', { n: layer.style.width ?? t('layers.byZoom') })} min={0.5} max={12} step={0.5} value={layer.style.width ?? 2} onChange={(width, save) => style({ width }, save)} />}
            {!!has.line && <label className="check"><input type="checkbox" checked={!!layer.style.dash} onChange={(e) => style({ dash: e.target.checked })} />{t('layers.dash')}</label>}
            {!!has.point && <Range label={t('layers.radius', { n: layer.style.radius ?? t('layers.byZoom') })} min={1} max={24} step={1} value={layer.style.radius ?? 5} onChange={(radius, save) => style({ radius }, save)} />}
            <label className="check"><input type="checkbox" checked={layer.style.label ?? ['park', 'boundary', 'road'].includes(layer.category ?? '')} onChange={(e) => style({ label: e.target.checked })} />{t('layers.labels')}</label>
            {Object.keys(layer.style).length > 0 && <div><button className="link small" onClick={() => onChange({ style: {} }, true)}>{t('layers.styleReset')}</button></div>}
          </fieldset>
        )}
        {!layer.run_id && (
          <fieldset className="stack tight"><legend style={{ fontWeight: 500, marginBottom: 6 }}>{t('layers.zoom')}</legend>
            <div className="row"><Input label={t('layers.zoomFrom')} type="number" min={0} max={23} step={1} defaultValue={layer.min_zoom} onBlur={(e) => { const v = limit(e.target.value, 0); if (v !== layer.min_zoom) range({ min_zoom: v }) }} /><Input label={t('layers.zoomTo')} type="number" min={1} max={24} step={1} defaultValue={layer.max_zoom} onBlur={(e) => { const v = limit(e.target.value, 24); if (v !== layer.max_zoom) range({ max_zoom: v }) }} /></div>
            <p className="small muted">{t('layers.zoomText', { n: now === undefined ? '–' : f.number(now, 1) })}</p>
          </fieldset>
        )}
        {!layer.run_id && <Input label={t('layers.search')} value={search} maxLength={100} onChange={(e) => setSearch(e.target.value)} onBlur={() => search.trim() !== (layer.filter?.name ?? '') && filter({ name: search.trim() })} />}
        {named.length > 1 && (
          <fieldset className="field"><legend style={{ fontWeight: 500, marginBottom: 6 }}>{t('layers.kinds')}</legend>
            <div style={{ maxHeight: 220, overflow: 'auto' }}>
              {named.map((k) => { const on = !kinds.length || kinds.includes(k.kind!); return <label key={k.kind} className="check"><input type="checkbox" checked={on} onChange={(e) => { const all = named.map((x) => x.kind!); const next = e.target.checked ? [...kinds, k.kind!] : (kinds.length ? kinds : all).filter((x) => x !== k.kind); filter({ kinds: next.length === all.length ? [] : next }) }} /><span className="clip">{t.has(`kinds.${k.kind}`) ? t(`kinds.${k.kind}`) : k.kind!.replaceAll('_', ' ')}</span><span className="muted small num">{k.count}</span></label> })}
            </div>
          </fieldset>
        )}
        <p className="small muted">{[...(['point', 'line', 'polygon'] as const).filter((k) => has[k]).map((k) => t(`layers.count_${k}`, { n: has[k]! })), layer.source?.dataset, layer.source?.provider, layer.source?.license].filter(Boolean).join(' · ')}</p>
        {!edit && <p className="note">{t('layers.localOnly')}</p>}
        <ErrorNote error={copy.error} />
        <div className="foot">
          {edit && <Button tone="danger" onClick={() => setDeleting(true)}>{t('layers.remove')}</Button>}
          {edit && <Button disabled={copy.isPending} onClick={() => copy.mutate()}>{t('layers.copy')}</Button>}
          <Button tone="primary" onClick={onClose}>{t('common.done')}</Button>
        </div>
        {deleting && <Confirm title={t('layers.remove')} text={t('layers.removeText', { name: layer.name })} action={t('layers.remove')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setDeleting(false)} />}
      </div>
    </Dialog>
  )
}

/** Saved settings of all layers: keep, return to, copy, rename, delete. */
export function LayerSets({ layers }: { layers: Layer[] }) {
  const t = useTranslations()
  const say = useToast()
  const text = useErrorText()
  const [name, setName] = useState('')
  const [chosen, setChosen] = useState<LayerSet | null>(null)
  const fail = (e: unknown) => say(text(e), true)
  const refresh = ['layer-sets']
  const sets = useWs<List<LayerSet>>('/layer-sets?limit=100')
  const save = useWrite<void>((_, b) => api(`${b}/layer-sets`, { body: { name: name.trim() } }), refresh, () => { setName(''); say(t('sets.saved')) })
  const apply = useWrite<LayerSet, { applied: number; missing: string[] }>((s, b) => api(`${b}/layer-sets/${s.id}/apply`, { body: { seen: Object.fromEntries(layers.map((l) => [l.id, l.revision])) } }), ['layers'], (r) => say(r.missing.length ? t('sets.appliedWithout', { name: r.missing.join(', ') }) : t('sets.applied')))
  const update = useWrite<{ s: LayerSet; body: Record<string, unknown> }>(({ s, body }, b) => api(`${b}/layer-sets/${s.id}`, { method: 'PATCH', body: { ...body, revision: s.revision } }), refresh, () => { setChosen(null); say(t('sets.saved')) })
  const copy = useWrite<LayerSet>((s, b) => api(`${b}/layer-sets/${s.id}/duplicate`, { body: { name: t('layers.copyOf', { name: s.name }).slice(0, 120) } }), refresh, () => setChosen(null))
  const remove = useWrite<LayerSet>((s, b) => api(`${b}/layer-sets/${s.id}`, { method: 'DELETE' }), refresh, () => setChosen(null))
  return (
    <>
      <Menu label={t('sets.title')} icon="save" align="right">
        {(close) => (
          <div className="stack tight" style={{ padding: 6, width: 290 }}>
            <strong>{t('sets.title')}</strong>
            <Load of={sets} height={40}>
              {(d) => d.items.length ? <>{d.items.map((s) => <div key={s.id} className="row between"><button className="item clip" title={t('sets.apply')} disabled={apply.isPending} onClick={() => { close(); apply.mutate(s, { onError: fail }) }}>{s.name}</button><Button icon="more" tone="quiet" aria-label={t('layers.actions', { name: s.name })} onClick={() => { close(); setChosen(s) }} /></div>)}</> : <p className="muted small">{t('sets.none')}</p>}
            </Load>
            <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) save.mutate(undefined, { onError: fail }) }}><input className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder={t('sets.name')} aria-label={t('sets.name')} /><Button type="submit" disabled={!name.trim() || save.isPending}>{t('common.save')}</Button></form>
          </div>
        )}
      </Menu>
      {chosen && (
        <Dialog title={chosen.name} onClose={() => setChosen(null)}>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); update.mutate({ s: chosen, body: { name: String(new FormData(e.currentTarget).get('name')).trim() } }) }}>
            <Input label={t('common.name')} name="name" required maxLength={120} defaultValue={chosen.name} />
            <p className="small muted">{t('sets.holds', { n: chosen.layers.length })}{chosen.created_by && ` · ${chosen.created_by}`}</p>
            <div className="row wrap"><Button onClick={() => update.mutate({ s: chosen, body: { capture: true } })}>{t('sets.replace')}</Button><Button onClick={() => copy.mutate(chosen)}>{t('layers.copy')}</Button><Button tone="danger" onClick={() => remove.mutate(chosen)}>{t('common.delete')}</Button></div>
            <ErrorNote error={update.error ?? copy.error ?? remove.error} />
            <div className="foot"><Button onClick={() => setChosen(null)}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={update.isPending}>{t('common.save')}</Button></div>
          </form>
        </Dialog>
      )}
    </>
  )
}
