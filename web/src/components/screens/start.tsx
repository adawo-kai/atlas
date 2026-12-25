'use client'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { Geometry } from 'geojson'
import { useLocale, useTranslations } from 'next-intl'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { useEffect, useState } from 'react'
import { api, ApiError } from '@/lib/api'
import { bboxOf } from '@/lib/geo'
import { useMe } from '@/lib/hooks'
import type { BBox, Me, Org, Workspace } from '@/lib/types'
import { LanguageSwitch } from '../door'
import { Mark } from '../icons'
import { CityMap } from '../map'
import { UserMenu } from '../shell'
import { Area, Button, ErrorNote, Input, Loading, Select } from '../ui'

export function OuterFrame({ children }: { children: React.ReactNode }) {
  const me = useMe()
  const router = useRouter()
  const out = me.error instanceof ApiError && me.error.status === 401
  useEffect(() => { if (out) router.replace('/login') }, [out, router])
  return (
    <div style={{ minHeight: '100dvh', background: 'var(--surface)' }}>
      <header className="topbar" style={{ height: 56, padding: '0 24px' }}><Link className="row" style={{ fontWeight: 600 }} href="/w"><Mark />ATLAS</Link><span className="grow" /><LanguageSwitch /><UserMenu /></header>
      <main className="centre">{me.data ? children : me.error && !out ? <ErrorNote error={me.error} retry={() => void me.refetch()} /> : <Loading height={300} />}</main>
    </div>
  )
}

const WORLD: BBox = [-120, -45, 150, 65]
type Way = 'demo' | 'own'

function NewWorkspace({ org }: { org: Org }) {
  const t = useTranslations()
  const router = useRouter()
  const client = useQueryClient()
  const [way, setWay] = useState<Way>('demo')
  const [box, setBox] = useState<string[]>(['', '', '', ''])
  const [drawing, setDrawing] = useState(false)
  const go = (id: string) => { void client.invalidateQueries({ queryKey: ['workspaces'] }); router.push(`/w/${id}/overview`) }
  const demo = useMutation({ mutationFn: () => api<{ workspace: Workspace }>(`/organizations/${org.id}/demo`, { method: 'POST' }), onSuccess: (r) => go(r.workspace.id) })
  const own = useMutation({ mutationFn: (body: Record<string, unknown>) => api<Workspace>(`/organizations/${org.id}/workspaces`, { body }), onSuccess: (r) => router.push(`/w/${r.id}/data`) })
  const numbers = box.map(Number)
  const valid = box.every((x) => x.trim() !== '' && Number.isFinite(Number(x))) && numbers[0] < numbers[2] && numbers[1] < numbers[3]
  const drawn = (g: Geometry | null) => { setDrawing(false); const b = bboxOf(g); if (b) setBox(b.map((x) => x.toFixed(5))) }
  return (
    <section className="stack" style={{ gap: 24 }}>
      <div className="stack tight"><h1 style={{ fontSize: 28, lineHeight: '34px', fontWeight: 600 }}>{t('start.city')}</h1><p className="muted">{t('start.cityText', { name: org.name })}</p></div>
      <fieldset className="cols"><legend className="vh">{t('start.city')}</legend>
        {(['demo', 'own'] as const).map((w) => (
          <label key={w} className="panel row top" style={{ gap: 12, cursor: 'pointer', borderColor: way === w ? 'var(--accent)' : undefined }}>
            <input type="radio" name="way" checked={way === w} onChange={() => setWay(w)} style={{ marginTop: 3 }} /><span><strong>{t(`start.${w}`)}</strong><br /><span className="muted">{t(`start.${w}Text`)}</span></span>
          </label>
        ))}
      </fieldset>
      {way === 'demo' ? (
        <div className="stack"><ErrorNote error={demo.error} /><div><Button tone="primary" className="big" disabled={demo.isPending} onClick={() => demo.mutate()}>{t('start.openDemo')}</Button></div></div>
      ) : (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); const x = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>; own.mutate({ name: x.name.trim(), city: x.city.trim(), country: x.country.trim() || null, description: x.description.trim() || null, visibility: x.visibility, bbox: numbers }) }}>
          <div className="cols">
            <div className="stack">
              <Input label={t('common.name')} name="name" required maxLength={120} hint={t('start.nameHint')} />
              <Input label={t('ws.city')} name="city" required maxLength={120} />
              <Input label={t('ws.country')} name="country" maxLength={80} />
              <Area label={t('common.description')} name="description" maxLength={4000} />
              <Select label={t('ws.visibility')} name="visibility" options={[['org', t('ws.visible_org')], ['restricted', t('ws.visible_restricted')]]} />
            </div>
            <div className="stack">
              <div className="stack tight"><h2>{t('ws.bounds')}</h2><p className="muted">{t('start.boundsText')}</p></div>
              <div className="framed" style={{ height: 300 }}><CityMap workspace="none" bbox={WORLD} layers={[]} label={t('ws.bounds')} basemap="osm" draw={drawing ? 'polygon' : null} onDraw={drawn} outline={valid ? { type: 'Polygon', coordinates: [[[numbers[0], numbers[1]], [numbers[2], numbers[1]], [numbers[2], numbers[3]], [numbers[0], numbers[3]], [numbers[0], numbers[1]]]] } : null} /></div>
              <div className="row between"><Button icon="area" aria-pressed={drawing} onClick={() => setDrawing((x) => !x)}>{t('start.draw')}</Button><span className="small muted">{t('map.outside')}</span></div>
              <div className="cols" style={{ gap: 12 }}>{(['west', 'south', 'east', 'north'] as const).map((k, i) => <Input key={k} label={t(`start.${k}`)} inputMode="decimal" required value={box[i]} onChange={(e) => setBox(box.map((x, j) => (j === i ? e.target.value.replace(',', '.') : x)))} />)}</div>
            </div>
          </div>
          <ErrorNote error={own.error} />
          <div><Button type="submit" tone="primary" className="big" disabled={!valid || own.isPending}>{t('start.createCity')}</Button></div>
        </form>
      )}
    </section>
  )
}

function NewOrg({ onDone }: { onDone: (id: string) => void }) {
  const t = useTranslations()
  const locale = useLocale()
  const client = useQueryClient()
  const create = useMutation({ mutationFn: (name: string) => api<Org>('/organizations', { body: { name, default_locale: locale } }), onSuccess: async (o) => { client.setQueryData(['me'], await api<Me>('/auth/me')); onDone(o.id) } })
  return (
    <form className="stack" style={{ maxWidth: 440 }} onSubmit={(e) => { e.preventDefault(); create.mutate(String(new FormData(e.currentTarget).get('name')).trim()) }}>
      <div className="stack tight"><h1 style={{ fontSize: 28, lineHeight: '34px', fontWeight: 600 }}>{t('start.org')}</h1><p className="muted">{t('start.orgText')}</p></div>
      <Input label={t('org.name')} name="name" required maxLength={120} autoFocus hint={t('start.orgHint')} />
      <ErrorNote error={create.error} />
      <div><Button type="submit" tone="primary" className="big" disabled={create.isPending}>{t('common.continue')}</Button></div>
    </form>
  )
}

function Steps() {
  const t = useTranslations()
  const me = useMe().data!
  const search = useSearchParams()
  const router = useRouter()
  const may = me.organizations.filter((o) => o.permissions.includes('workspace.create'))
  const asked = search.get('org')
  const org = asked === 'new' ? undefined : may.find((o) => o.id === asked) ?? may[0]
  return org ? <><NewWorkspace org={org} />{may.length > 1 && <Select label={t('start.inOrg')} value={org.id} options={may.map((o) => [o.id, o.name])} onChange={(e) => router.replace(`/start?org=${e.target.value}`)} />}</> : <NewOrg onDone={(id) => router.replace(`/start?org=${id}`)} />
}
export const Start = () => <OuterFrame><Steps /></OuterFrame>
