'use client'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslations } from 'next-intl'
import { useRouter, useSearchParams } from 'next/navigation'
import { useState, type FormEvent } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useErrorText, useMe, useSeen, useWorkspace, useWrite } from '@/lib/hooks'
import type { Activity, List, Me, Member, Org } from '@/lib/types'
import { ActivityList } from '../activity'
import { PageHead, setLocale } from '../shell'
import { Area, Button, Confirm, ErrorNote, Input, Load, Pill, Select, Tabs, useToast } from '../ui'
import { ROLES } from './team'

const text = (form: FormData, k: string) => String(form.get(k) ?? '').trim()
const onForm = (go: (f: FormData, el: HTMLFormElement) => void) => (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); go(new FormData(e.currentTarget), e.currentTarget) }

/** Reads and writes of the organization, next to those of the workspace. */
function useOrg<T>(org: string, path: string) { return useQuery({ queryKey: ['org', org, path], queryFn: () => api<T>(`/organizations/${org}${path}`) }) }
function useOrgWrite<B>(org: string, call: (b: B, base: string) => Promise<unknown>, done?: (r: unknown) => void) {
  const client = useQueryClient()
  return useMutation({ mutationFn: (b: B) => call(b, `/organizations/${org}`), onSuccess: (r) => { done?.(r); void client.invalidateQueries({ queryKey: ['org', org] }); void client.invalidateQueries({ queryKey: ['me'] }) } })
}

function Profile() {
  const t = useTranslations()
  const f = useFormat()
  const say = useToast()
  const router = useRouter()
  const client = useQueryClient()
  const me = useMe().data!.user
  const save = useMutation({
    mutationFn: (body: Record<string, string>) => api<Me>('/auth/me', { method: 'PATCH', body }),
    onSuccess: (r) => { client.setQueryData(['me'], r); say(t('settings.saved')); if (r.user.locale !== f.locale) { setLocale(r.user.locale); void client.invalidateQueries({ queryKey: ['ws'] }); router.refresh() } },
  })
  const password = useMutation({ mutationFn: (body: { current: string; new: string }) => api('/auth/password', { body }), onSuccess: () => { say(t('settings.passwordSaved')); void sessions.refetch() } })
  const sessions = useQuery({ queryKey: ['sessions'], queryFn: () => api<{ items: { id: string; user_agent: string; created_at: string; current: boolean }[] }>('/auth/sessions') })
  const signins = useQuery({ queryKey: ['signins'], queryFn: () => api<{ items: { id: number; kind: string; ip: string | null; agent: string | null; created_at: string }[] }>('/auth/activity') })
  const end = useMutation({ mutationFn: (id: string) => api(`/auth/sessions/${id}`, { method: 'DELETE' }), onSuccess: () => sessions.refetch() })
  const zones = Intl.supportedValuesOf('timeZone')
  return (
    <div className="cols">
      <form className="panel stack" onSubmit={onForm((x) => save.mutate({ name: text(x, 'name'), locale: text(x, 'locale'), units: text(x, 'units'), timezone: text(x, 'timezone') }))}>
        <h2>{t('settings.profile')}</h2>
        <Input label={t('common.person')} name="name" required maxLength={120} defaultValue={me.name} />
        <p><span className="muted">{t('auth.email')}</span><br />{me.email}</p>
        <Select label={t('settings.language')} name="locale" defaultValue={me.locale} options={[['en', 'English'], ['ru', 'Русский']]} />
        <Select label={t('settings.units')} name="units" defaultValue={me.units} options={[['metric', t('settings.metric')], ['imperial', t('settings.imperial')]]} hint={t('settings.unitsHint')} />
        <Select label={t('settings.timezone')} name="timezone" defaultValue={me.timezone} options={['UTC', ...zones.filter((z) => z !== 'UTC')].map((z) => [z, z])} />
        <ErrorNote error={save.error} />
        <div><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div>
      </form>
      <div className="stack" style={{ gap: 24 }}>
        <form className="panel stack" onSubmit={onForm((x, el) => password.mutate({ current: String(x.get('current')), new: String(x.get('new')) }, { onSuccess: () => el.reset() }))}>
          <h2>{t('settings.password')}</h2>
          <input type="email" name="username" autoComplete="username" value={me.email} readOnly hidden />
          <Input label={t('settings.currentPassword')} name="current" type="password" autoComplete="current-password" required />
          <Input label={t('settings.newPassword')} name="new" type="password" autoComplete="new-password" minLength={10} maxLength={200} required hint={t('auth.passwordHint')} />
          <p className="small muted">{t('settings.passwordText')}</p>
          <ErrorNote error={password.error} />
          <div><Button type="submit" disabled={password.isPending}>{t('settings.changePassword')}</Button></div>
        </form>
        <TwoStep onChange={() => void sessions.refetch()} />
        <section className="panel stack"><h2>{t('settings.sessions')}</h2>
          <Load of={sessions} height={80}>{(d) => <ul className="list">{d.items.map((s) => <li key={s.id} className="row between"><span style={{ minWidth: 0 }}><span className="clip" style={{ display: 'block' }} title={s.user_agent}>{browser(s.user_agent)}</span><span className="small muted">{f.time(s.created_at)}</span></span>{s.current ? <Pill tone="positive">{t('settings.thisDevice')}</Pill> : <Button tone="danger" onClick={() => end.mutate(s.id)}>{t('settings.end')}</Button>}</li>)}</ul>}</Load>
        </section>
        <section className="panel stack"><h2>{t('signins.title')}</h2><p className="small muted">{t('signins.text')}</p>
          <Load of={signins} height={80}>{(d) => <ul className="list" style={{ maxHeight: 320, overflow: 'auto' }}>{d.items.map((e) => <li key={e.id} className="row between top"><span><span className={BAD.includes(e.kind) ? 'down' : ''}>{t.has(`event.${e.kind}`) ? t(`event.${e.kind}`) : e.kind}</span><span className="small muted" style={{ display: 'block' }}>{[e.agent && browser(e.agent), e.ip].filter(Boolean).join(', ')}</span></span><time className="small muted" style={{ whiteSpace: 'nowrap' }}>{f.time(e.created_at)}</time></li>)}</ul>}</Load>
        </section>
      </div>
    </div>
  )
}

const BAD = ['sign_in_failed', 'code_failed', 'sign_in_blocked']

/** Two-step sign-in: password, then the QR code and a first code of the app, then the recovery codes, which are shown once. */
function TwoStep({ onChange }: { onChange: () => void }) {
  const t = useTranslations()
  const say = useToast()
  const client = useQueryClient()
  const me = useMe().data!.user
  const [codes, setCodes] = useState<string[] | null>(null)
  const refresh = () => { void client.invalidateQueries({ queryKey: ['me'] }); onChange() }
  const start = useMutation({ mutationFn: (password: string) => api<{ secret: string; qr: string }>('/auth/two-step', { body: { password } }) })
  const confirm = useMutation({ mutationFn: (code: string) => api<{ recovery_codes: string[] }>('/auth/two-step/confirm', { body: { code } }), onSuccess: (r) => { setCodes(r.recovery_codes); start.reset(); refresh() } })
  const off = useMutation({ mutationFn: (body: { password: string; code: string }) => api('/auth/two-step/off', { body }), onSuccess: () => { say(t('twoStep.isOff')); refresh() } })
  const copy = () => void navigator.clipboard.writeText(codes!.join('\n')).then(() => say(t('members.copied')), () => say(t('members.copyFailed'), true))
  const offer = start.data
  return (
    <section className="panel stack" aria-labelledby="two-step">
      <div className="row between"><h2 id="two-step">{t('twoStep.title')}</h2><Pill tone={me.two_step ? 'positive' : ''}>{t(me.two_step ? 'twoStep.on' : 'twoStep.off')}</Pill></div>
      {codes ? (
        <>
          <p>{t('twoStep.codesText')}</p>
          <ul className="codes mono">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
          <div className="row"><Button onClick={copy}>{t('twoStep.copy')}</Button><Button tone="primary" onClick={() => setCodes(null)}>{t('twoStep.kept')}</Button></div>
        </>
      ) : me.two_step ? (
        <form className="stack" onSubmit={onForm((x) => off.mutate({ password: String(x.get('password')), code: text(x, 'code') }))}>
          <p className="muted">{t('twoStep.left', { n: me.recovery_left })}</p>
          <Input label={t('settings.currentPassword')} name="password" type="password" autoComplete="current-password" required />
          <Input label={t('twoStep.code')} name="code" autoComplete="one-time-code" required maxLength={40} hint={t('twoStep.codeOrRecovery')} />
          <ErrorNote error={off.error} />
          <div><Button type="submit" tone="danger" disabled={off.isPending}>{t('twoStep.turnOff')}</Button></div>
        </form>
      ) : offer ? (
        <form className="stack" onSubmit={onForm((x) => confirm.mutate(text(x, 'code')))}>
          <p>{t('twoStep.scan')}</p>
          {/* The picture is made by the server from the secret and comes as a data address, so nothing is asked from outside. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={offer.qr} alt={t('twoStep.qr')} width={200} height={200} />
          <p className="small"><span className="muted">{t('twoStep.byHand')}</span><br /><span className="mono" style={{ overflowWrap: 'anywhere' }}>{offer.secret.replace(/(.{4})/g, '$1 ').trim()}</span></p>
          <Input label={t('twoStep.code')} name="code" inputMode="numeric" autoComplete="one-time-code" required maxLength={10} autoFocus />
          <ErrorNote error={confirm.error} />
          <div className="row"><Button onClick={() => { start.reset(); confirm.reset() }}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={confirm.isPending}>{t('twoStep.turnOn')}</Button></div>
        </form>
      ) : (
        <form className="stack" onSubmit={onForm((x) => start.mutate(String(x.get('password'))))}>
          <p className="muted">{t('twoStep.text')}</p>
          <Input label={t('settings.currentPassword')} name="password" type="password" autoComplete="current-password" required />
          <ErrorNote error={start.error} />
          <div><Button type="submit" disabled={start.isPending}>{t('twoStep.setUp')}</Button></div>
        </form>
      )}
    </section>
  )
}
const browser = (ua: string) => `${/Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : ua.split(/[ /]/)[0] || '–'}, ${/Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iOS' : /Windows/.test(ua) ? 'Windows' : /Mac OS/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '–'}`

function WorkspaceTab() {
  const t = useTranslations()
  const say = useToast()
  const can = useCan()
  const router = useRouter()
  const ws = useWorkspace().data!
  const seen = useSeen(ws)
  const [deleting, setDeleting] = useState(false)
  const save = useWrite<Record<string, unknown>, object>((body, b) => api(b, { method: 'PATCH', body }), [''], (r) => { seen.saw(r); say(t('settings.saved')) })
  const remove = useWrite<string>((name, b) => api(`${b}/delete`, { body: { name } }), [], () => router.replace('/w'))
  const may = can('workspace.manage')
  return (
    <div className="stack" style={{ maxWidth: 560, gap: 24 }}>
      <form className="panel" onSubmit={onForm((x) => save.mutate(seen.edit({ name: text(x, 'name'), city: text(x, 'city'), country: text(x, 'country') || null, description: text(x, 'description') || null, visibility: text(x, 'visibility') }), { onError: seen.failed }))}>
        <fieldset className="stack" disabled={!may}>
          <Input label={t('common.name')} name="name" required maxLength={120} defaultValue={ws.name} />
          <Input label={t('ws.city')} name="city" required maxLength={120} defaultValue={ws.city} />
          <Input label={t('ws.country')} name="country" maxLength={80} defaultValue={ws.country ?? ''} />
          <Area label={t('common.description')} name="description" maxLength={4000} defaultValue={ws.description ?? ''} />
          <Select label={t('ws.visibility')} name="visibility" defaultValue={ws.visibility} options={[['org', t('ws.visible_org')], ['restricted', t('ws.visible_restricted')]]} />
          <dl className="facts small"><dt>{t('ws.bounds')}</dt><dd className="num">{ws.bbox.map((x) => x.toFixed(4)).join(', ')}</dd><dt>{t('ws.crs')}</dt><dd>EPSG:{ws.metric_srid}</dd></dl>
          <ErrorNote error={save.error} />
          {may ? <div><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div> : <p className="muted">{t('common.readOnly')}</p>}
        </fieldset>
      </form>
      {may && <div><Button tone="danger" icon="trash" onClick={() => setDeleting(true)}>{t('ws.delete')}</Button></div>}
      {deleting && <Confirm title={t('ws.delete')} text={t('ws.deleteText')} match={ws.name} action={t('common.delete')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate(ws.name)} onClose={() => setDeleting(false)} />}
    </div>
  )
}

type OrgData = Org & { retention_days: number }
function OrgTab({ org, owner }: { org: string; owner: boolean }) {
  const data = useOrg<OrgData>(org, '')
  return <Load of={data} height={300}>{(o) => <OrgForm org={org} owner={owner} o={o} />}</Load>
}

function OrgForm({ org, owner, o }: { org: string; owner: boolean; o: OrgData }) {
  const t = useTranslations()
  const say = useToast()
  const seen = useSeen(o)
  const router = useRouter()
  const client = useQueryClient()
  const [deleting, setDeleting] = useState(false)
  const save = useOrgWrite<Record<string, unknown>>(org, (body, b) => api(b, { method: 'PATCH', body }), (r) => { seen.saw(r as OrgData); say(t('settings.saved')) })
  const remove = useOrgWrite<string>(org, (name, b) => api(`${b}/delete`, { body: { name } }), () => { client.clear(); router.replace('/w') })
  return (
        <div className="stack" style={{ maxWidth: 560, gap: 24 }}>
          <form className="panel" onSubmit={onForm((x) => save.mutate(seen.edit({ name: text(x, 'name'), default_locale: text(x, 'default_locale'), retention_days: Number(text(x, 'retention_days')) }), { onError: seen.failed }))}>
            <fieldset className="stack" disabled={!owner}>
              <Input label={t('org.name')} name="name" required maxLength={120} defaultValue={o.name} />
              <Select label={t('org.locale')} name="default_locale" defaultValue={o.default_locale} options={[['en', 'English'], ['ru', 'Русский']]} />
              <Input label={t('org.retention')} name="retention_days" type="number" min={30} max={3650} required defaultValue={o.retention_days} hint={t('org.retentionHint')} />
              <ErrorNote error={save.error} />
              {owner ? <div><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div> : <p className="muted">{t('common.readOnly')}</p>}
            </fieldset>
          </form>
          {owner && <div><Button tone="danger" icon="trash" onClick={() => setDeleting(true)}>{t('org.delete')}</Button></div>}
          {deleting && <Confirm title={t('org.delete')} text={t('org.deleteText')} match={o.name} action={t('common.delete')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate(o.name)} onClose={() => setDeleting(false)} />}
        </div>
  )
}

interface Invited { id: string; email: string; role: string; expires_at: string }
function MembersTab({ org, owner }: { org: string; owner: boolean }) {
  const t = useTranslations()
  const f = useFormat()
  const say = useToast()
  const error = useErrorText()
  const [link, setLink] = useState<{ email: string; url: string } | null>(null)
  const [removing, setRemoving] = useState<Member | null>(null)
  const members = useOrg<{ items: Member[] }>(org, '/members')
  const invited = useOrg<{ items: Invited[] }>(org, '/invitations')
  const invite = useOrgWrite<{ email: string; role: string }>(org, (body, b) => api(`${b}/invitations`, { body }), (r) => { const x = r as Invited & { token: string }; setLink({ email: x.email, url: `${window.location.origin}/invite/${x.token}` }) })
  const revoke = useOrgWrite<string>(org, (id, b) => api(`${b}/invitations/${id}`, { method: 'DELETE' }))
  const role = useOrgWrite<{ id: string; role: string }>(org, (x, b) => api(`${b}/members/${x.id}`, { method: 'PATCH', body: { role: x.role } }))
  const remove = useOrgWrite<string>(org, (id, b) => api(`${b}/members/${id}`, { method: 'DELETE' }), () => setRemoving(null))
  const copy = () => { if (link) void navigator.clipboard.writeText(link.url).then(() => say(t('members.copied')), () => say(t('members.copyFailed'), true)) }
  return (
    <div className="stack" style={{ gap: 24 }}>
      <form className="panel stack" style={{ maxWidth: 560 }} onSubmit={onForm((x, el) => invite.mutate({ email: text(x, 'email'), role: text(x, 'role') }, { onSuccess: () => el.reset() }))}>
        <div><h2>{t('members.invite')}</h2><p className="muted">{t('members.inviteText')}</p></div>
        <Input label={t('auth.email')} name="email" type="email" required maxLength={254} autoComplete="off" />
        <Select label={t('team.role')} name="role" defaultValue="analyst" options={ROLES.map((r) => [r, t(`role.${r}`)])} />
        <ErrorNote error={invite.error} />
        <div><Button type="submit" tone="primary" disabled={invite.isPending}>{t('members.makeLink')}</Button></div>
        {link && <div className="note positive stack tight" role="status"><p>{t('members.link', { email: link.email })}</p><p className="mono" style={{ overflowWrap: 'anywhere' }}>{link.url}</p><div><Button onClick={copy}>{t('members.copy')}</Button></div></div>}
      </form>
      <Load of={members} height={200}>
        {(d) => (
          <div className="table"><table>
            <thead><tr><th scope="col">{t('common.person')}</th><th scope="col">{t('auth.email')}</th><th scope="col">{t('team.role')}</th><th scope="col">{t('members.since')}</th><th scope="col"><span className="vh">{t('common.more')}</span></th></tr></thead>
            <tbody>{d.items.map((m) => {
              const locked = m.role === 'owner' && !owner
              return <tr key={m.user_id}><td>{m.name}{m.you && <span className="muted"> ({t('team.you')})</span>}{m.two_step && <> <Pill tone="positive">{t('members.twoStep')}</Pill></>}</td><td>{m.email}</td>
                <td>{locked ? t(`role.${m.role}`) : <select className="input" style={{ width: 'auto' }} value={m.role} aria-label={t('team.roleOf', { name: m.name })} onChange={(e) => role.mutate({ id: m.user_id, role: e.target.value }, { onError: (x) => say(error(x), true) })}>{(owner ? ['owner', ...ROLES] : ROLES).map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}</select>}</td>
                <td style={{ whiteSpace: 'nowrap' }}>{f.day(m.since)}</td><td className="right">{!locked && <button className="link" onClick={() => setRemoving(m)}>{t(m.you ? 'members.leave' : 'members.remove')}</button>}</td></tr>
            })}</tbody>
          </table></div>
        )}
      </Load>
      {!!invited.data?.items.length && <section className="stack tight"><h2>{t('members.waiting')}</h2><ul className="list">{invited.data.items.map((i) => <li key={i.id} className="row between"><span>{i.email}, {t(`role.${i.role}`)} <span className="small muted">{t('members.until', { date: f.day(i.expires_at) })}</span></span><button className="link" onClick={() => revoke.mutate(i.id)}>{t('members.revoke')}</button></li>)}</ul></section>}
      {removing && <Confirm title={t(removing.you ? 'members.leave' : 'members.remove')} text={t('members.removeText', { name: removing.name })} action={t(removing.you ? 'members.leave' : 'members.remove')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate(removing.user_id)} onClose={() => setRemoving(null)} />}
    </div>
  )
}

interface Admin {
  members: number; workspaces: number; datasets: number; features: number; jobs: Record<string, number>; oldest_queued_at: string | null
  failed_jobs: { id: string; kind: string; workspace: string; error: string | null; created_at: string }[]
  ai: { provider: string; model: string | null; usage_30_days: { provider: string; model: string | null; requests: number; input_tokens: number | null; output_tokens: number | null }[] }; limits: { max_upload_mb: number; max_features_per_import: number; retention_days: number }
  safety: { backup: { last_good: Copy | null; last: Copy | null; every_hours: number; second_place: boolean; encrypted: boolean; overdue: boolean; failed_30_days: number }; errors_7_days: number; refused_7_days: number; events: { id: number; kind: string; user: string; created_at: string }[] }
}
interface Copy { at: string; status: string; size_bytes: number | null; copied: boolean | null; error: string | null; checked_at: string | null; check_ok: boolean | null }

function Safety({ s }: { s: Admin['safety'] }) {
  const t = useTranslations()
  const f = useFormat()
  const b = s.backup, good = b.last_good
  return (
    <div className="cols">
      <section className="panel stack tight" data-testid="backups"><div className="row between"><h2>{t('safety.backups')}</h2><Pill tone={b.overdue || !good ? 'negative' : 'positive'}>{t(!good ? 'safety.never' : b.overdue ? 'safety.overdue' : 'safety.fresh')}</Pill></div>
        <dl className="facts">
          <dt>{t('safety.last')}</dt><dd>{good ? `${f.time(good.at)}${good.size_bytes ? `, ${f.number(good.size_bytes / 1048576, 1)} MB` : ''}` : '–'}</dd>
          <dt>{t('safety.checked')}</dt><dd>{good?.checked_at ? `${t(good.check_ok ? 'safety.checkOk' : 'safety.checkBad')}, ${f.time(good.checked_at)}` : t('safety.notChecked')}</dd>
          <dt>{t('safety.every')}</dt><dd>{b.every_hours ? t('safety.hours', { n: b.every_hours }) : t('safety.byHand')}</dd>
          <dt>{t('safety.encrypted')}</dt><dd>{t(b.encrypted ? 'safety.yes' : 'safety.no')}</dd>
          <dt>{t('safety.failures')}</dt><dd className="num">{b.failed_30_days}</dd>
        </dl>
        {!b.second_place && <p className="note warning">{t('safety.onePlace')}</p>}
        {b.last?.status === 'failed' && b.last.error && <p className="small down">{b.last.error}</p>}
      </section>
      <section className="panel stack tight"><h2>{t('safety.events')}</h2>
        <dl className="facts"><dt>{t('safety.errors')}</dt><dd className="num">{s.errors_7_days}</dd><dt>{t('safety.refused')}</dt><dd className="num">{s.refused_7_days}</dd></dl>
        {s.events.length ? <ul className="list" style={{ maxHeight: 240, overflow: 'auto' }}>{s.events.map((e) => <li key={e.id} className="row between top"><span>{e.user}: {t.has(`event.${e.kind}`) ? t(`event.${e.kind}`) : e.kind}</span><time className="small muted" style={{ whiteSpace: 'nowrap' }}>{f.time(e.created_at)}</time></li>)}</ul> : <p className="muted">{t('safety.quiet')}</p>}
      </section>
    </div>
  )
}
function AdminTab({ org }: { org: string }) {
  const t = useTranslations()
  const f = useFormat()
  const [offset, setOffset] = useState(0)
  const admin = useOrg<Admin>(org, '/administration')
  const audit = useOrg<List<Activity>>(org, `/audit?limit=30&offset=${offset}`)
  return (
    <div className="stack" style={{ gap: 24 }}>
      <Load of={admin} height={200}>
        {(a) => (
          <>
            <dl className="kpis">{([['team.members', a.members], ['nav.workspaces', a.workspaces], ['admin.datasets', a.datasets], ['admin.features', a.features], ['admin.jobsDone', a.jobs.succeeded ?? 0], ['admin.jobsFailed', a.jobs.failed ?? 0]] as const).map(([k, v]) => <div key={k} className="kpi"><dt>{t(k)}</dt><dd>{f.number(v)}</dd></div>)}</dl>
            <div className="cols">
              <section className="panel stack tight"><h2>{t('admin.ai')}</h2><p>{a.ai.provider === 'local' ? t('copilot.local') : t('copilot.external', { model: a.ai.model ?? a.ai.provider })}</p>{a.ai.usage_30_days.length > 0 && <ul className="list">{a.ai.usage_30_days.map((u) => <li key={`${u.provider}${u.model}`}>{t('admin.usage', { model: u.model ?? u.provider, n: u.requests, input: f.number(u.input_tokens ?? 0), output: f.number(u.output_tokens ?? 0) })}</li>)}</ul>}</section>
              <section className="panel stack tight"><h2>{t('admin.limits')}</h2><dl className="facts"><dt>{t('admin.upload')}</dt><dd>{a.limits.max_upload_mb} MB</dd><dt>{t('admin.records')}</dt><dd className="num">{f.number(a.limits.max_features_per_import)}</dd><dt>{t('org.retention')}</dt><dd>{a.limits.retention_days}</dd></dl></section>
            </div>
            <Safety s={a.safety} />
            {a.failed_jobs.length > 0 && <section className="stack tight"><h2>{t('admin.failed')}</h2><ul className="list">{a.failed_jobs.map((j) => <li key={j.id}>{t(`jobs.${j.kind}`)}, {j.workspace} <span className="small muted">{f.time(j.created_at)}</span><div className="small down">{j.error}</div></li>)}</ul></section>}
          </>
        )}
      </Load>
      <section className="stack"><h2>{t('admin.audit')}</h2>
        <Load of={audit} height={300}>{(d) => <><ActivityList items={d.items} /><div className="row between"><span className="small muted">{t('common.range', { from: d.total ? d.offset + 1 : 0, to: Math.min(d.offset + d.limit, d.total), total: f.number(d.total) })}</span><div className="row"><Button disabled={!offset} onClick={() => setOffset(offset - 30)}>{t('common.back')}</Button><Button disabled={offset + 30 >= d.total} onClick={() => setOffset(offset + 30)}>{t('common.next')}</Button></div></div></>}</Load>
      </section>
    </div>
  )
}

export function Settings() {
  const t = useTranslations()
  const ws = useWorkspace().data!
  const me = useMe().data!
  const role = me.organizations.find((o) => o.id === ws.org_id)?.role
  const manage = role === 'owner' || role === 'admin'
  type Tab = 'profile' | 'workspace' | 'organization' | 'members' | 'administration'
  const items: [Tab, string][] = [['profile', t('settings.tabProfile')], ['workspace', t('settings.tabWorkspace')], ['organization', t('settings.tabOrganization')], ...(manage ? [['members', t('settings.tabMembers')], ['administration', t('settings.tabAdmin')]] as [Tab, string][] : [])]
  const asked = useSearchParams().get('tab') as Tab | null
  const tab = items.some(([k]) => k === asked) ? asked! : 'profile'
  return (
    <div className="page">
      <PageHead title={t('nav.settings')} />
      <Tabs label={t('nav.settings')} value={tab} onChange={(k) => window.history.replaceState(null, '', `?tab=${k}`)} items={items} />
      {tab === 'profile' ? <Profile /> : tab === 'workspace' ? <WorkspaceTab key={ws.id} /> : tab === 'organization' ? <OrgTab org={ws.org_id} owner={role === 'owner'} /> : tab === 'members' ? <MembersTab org={ws.org_id} owner={role === 'owner'} /> : <AdminTab org={ws.org_id} />}
    </div>
  )
}
