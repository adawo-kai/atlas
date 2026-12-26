'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useAreas, useCan, useScenarios, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { AreaSpec, ChatMessage, Conversation, Evidence, Job, List } from '@/lib/types'
import { Button, Empty, ErrorNote, Input, JobPill, Load, Loading, Pill, Progress, Select, Tabs } from '../ui'

interface AIStatus { provider: string; model: string | null; examples: string[]; tools: { name: string; description: string }[]; agents: { key: string; name: string; role: string; tools: string[] }[] }
interface Execution { id: string; agent: string; name: string; role: string; status: Job['status']; output: Record<string, unknown> | null; error: string | null; duration_ms: number | null; calls: { tool: string; ok: boolean; error_code: string | null; run_id: string | null; duration_ms: number | null }[] }
interface Focus { area: AreaSpec | null; scenario_version_id: string | null }

function Proof({ e }: { e: Evidence }) {
  const t = useTranslations()
  const f = useFormat()
  const ws = useWorkspace().data!
  const base = `/w/${ws.id}`
  if (!e.runs.length && !e.sources.length) return e.fallback_reason ? <p className="small muted">{t('copilot.fallback')}</p> : null
  return (
    <div className="stack tight" data-testid="evidence">
      {e.runs.some((r) => r.hypothetical) && <p className="note warning">{t('result.hypothetical')}</p>}
      <ul className="list">
        {e.runs.map((r) => (
          <li key={r.id} className="stack tight">
            <div className="row between wrap"><Link className="link" href={`${base}/analyses/${r.id}`}>{r.title}{r.area ? `, ${r.area}` : ''}</Link><span className="small muted">{t('copilot.methodV', { v: r.method_version })}</span></div>
            <details><summary className="small">{t('copilot.how')}</summary>
              <div className="stack tight small"><p>{r.method}</p>
                {r.assumptions.length > 0 && <div><strong>{t('result.assumptions')}</strong><ul className="bullets">{r.assumptions.map((x) => <li key={x}>{x}</li>)}</ul></div>}
                {r.limitations.length > 0 && <div><strong>{t('result.limitations')}</strong><ul className="bullets">{r.limitations.map((x) => <li key={x}>{x}</li>)}</ul></div>}
              </div>
            </details>
          </li>
        ))}
      </ul>
      {e.sources.length > 0 && <p className="small muted">{t('copilot.data')} {e.sources.map((s, i) => <span key={s.dataset_id}>{i > 0 && '; '}<Link className="link" href={`${base}/data/${s.dataset_id}`}>{s.dataset}</Link>{s.date ? ` (${f.day(s.date)})` : ''}</span>)}</p>}
      {e.interpretation && <p className="small muted">{t('copilot.interpretation', { model: e.model ?? e.provider })}</p>}
      {e.fallback_reason && <p className="small muted">{t('copilot.fallback')}</p>}
    </div>
  )
}

function FocusPicker({ value, onChange }: { value: Focus; onChange: (f: Focus) => void }) {
  const t = useTranslations()
  const areas = useAreas()
  const scenarios = useScenarios()
  return (
    <div className="cols" style={{ gap: 12 }}>
      <Select label={t('area.label')} value={value.area?.type === 'feature' ? value.area.id : ''} options={[['', t('area.workspace')], ...(areas.data?.items ?? []).map((a) => [a.id, a.name] as [string, string])]} onChange={(e) => onChange({ ...value, area: e.target.value ? { type: 'feature', id: e.target.value } : null })} />
      <Select label={t('copilot.scenario')} value={value.scenario_version_id ?? ''} options={[['', t('copilot.noScenario')], ...(scenarios.data?.items ?? []).filter((s) => s.versions[0].changes > 0).map((s) => [s.versions[0].id, s.name] as [string, string])]} onChange={(e) => onChange({ ...value, scenario_version_id: e.target.value || null })} />
    </div>
  )
}

function Chat({ id, status, onOpen, focus, setFocus }: { id: string | null; status: AIStatus; onOpen: (id: string) => void; focus: Focus; setFocus: (f: Focus) => void }) {
  const t = useTranslations()
  const can = useCan()
  const [text, setText] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const talk = useWs<Conversation & { messages: ChatMessage[] }>(id ? `/ai/conversations/${id}` : null)
  const ask = useWrite<string, { conversation: Conversation; message: ChatMessage }>((q, b) => api(`${b}/ai/${id ? `conversations/${id}/ask` : 'ask'}`, { body: { text: q, focus } }), ['ai/conversations', 'analyses'], (r) => { setText(''); if (!id) onOpen(r.conversation.id) })
  const messages = id ? talk.data?.messages ?? [] : []
  const waiting = ask.isPending ? ask.variables : null
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [messages.length, waiting])
  const send = (q: string) => { if (q.trim().length > 1 && !ask.isPending) ask.mutate(q.trim()) }
  return (
    <div className="chat">
      <div className="flow" aria-live="polite">
        {id && !talk.data && (talk.error ? <ErrorNote error={talk.error} /> : <Loading height={200} />)}
        {!id && !waiting && (
          <div className="stack">
            <h1 style={{ fontSize: 22, lineHeight: '28px', fontWeight: 600 }}>{t('nav.copilot')}</h1>
            <p className="muted">{t('copilot.text')}</p>
            <ul className="stack tight">{status.examples.map((x) => <li key={x}><button className="link" disabled={!can('ai.use')} onClick={() => send(x)}>{x}</button></li>)}</ul>
            <p className="small muted">{status.provider === 'local' ? t('copilot.local') : t('copilot.external', { model: status.model ?? status.provider })}</p>
          </div>
        )}
        {messages.map((m) => m.role === 'user' ? <p key={m.id} className="mine prewrap">{m.text}</p> : <article key={m.id} className="stack" data-testid="answer"><p className="prewrap" style={{ fontSize: 15, lineHeight: '24px' }}>{m.text}</p>{m.evidence && <Proof e={m.evidence} />}{m === messages.at(-1) && !waiting && can('ai.use') && !!m.evidence?.next?.length && <div className="stack tight"><p className="small muted">{t('copilot.next')}</p><ul className="stack tight">{m.evidence.next.map((x) => <li key={x}><button className="link" onClick={() => send(x)}>{x}</button></li>)}</ul></div>}</article>)}
        {waiting && <><p className="mine prewrap">{waiting}</p><div className="stack tight" role="status"><p className="muted">{t('copilot.working')}</p><Progress value={50} label={t('copilot.working')} /></div></>}
        <ErrorNote error={ask.error} />
        <div ref={end} />
      </div>
      {can('ai.use') ? (
        <form onSubmit={(e) => { e.preventDefault(); send(text) }}>
          <div className="stack tight">
            <FocusPicker value={focus} onChange={setFocus} />
            <div className="row top">
              <textarea className="input" rows={2} style={{ minHeight: 56 }} maxLength={2000} aria-label={t('copilot.question')} placeholder={t('copilot.question')} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(text) } }} />
              <Button type="submit" tone="primary" disabled={text.trim().length < 2 || ask.isPending}>{t('copilot.ask')}</Button>
            </div>
          </div>
        </form>
      ) : <form onSubmit={(e) => e.preventDefault()}><p className="muted">{t('common.readOnly')}</p></form>}
    </div>
  )
}

function Mission({ id }: { id: string }) {
  const t = useTranslations()
  const ws = useWorkspace().data!
  const mission = useWs<Job & { executions: Execution[] }>(`/ai/missions/${id}`, { every: (m) => (m && (m.status === 'queued' || m.status === 'running') ? 1000 : false) })
  return (
    <Load of={mission} height={300}>
      {(m) => (
        <div className="stack" style={{ gap: 20 }}>
          <div className="row between wrap"><h2>{t('mission.work')}</h2><JobPill status={m.status} /></div>
          {(m.status === 'queued' || m.status === 'running') && <Progress value={m.progress} label={t('status.running')} />}
          {m.error && <div className="note negative">{t.has(`errors.${m.error_code}`) ? t(`errors.${m.error_code}`) : m.error}</div>}
          {m.status === 'succeeded' && !!m.result?.report_id && <div className="note positive row between wrap"><span>{t(m.result.passed ? 'mission.passed' : 'mission.notPassed')}</span><Link className="btn" href={`/w/${ws.id}/reports/${m.result.report_id}`}>{t('mission.report')}</Link></div>}
          <ol className="list">
            {m.executions.map((x) => (
              <li key={x.id} className="stack tight">
                <div className="row between"><strong>{x.name}</strong>{x.status === 'succeeded' ? <span className="small muted">{x.duration_ms !== null && t('jobs.seconds', { n: (x.duration_ms / 1000).toFixed(1) })}</span> : <JobPill status={x.status} />}</div>
                <p className="small muted">{x.role}</p>
                {x.calls.length > 0 && <p className="small">{x.calls.map((c, i) => <span key={i}>{i > 0 && ', '}{c.run_id ? <Link className="link" href={`/w/${ws.id}/analyses/${c.run_id}`}>{t.has(`analysis.${c.tool}`) ? t(`analysis.${c.tool}`) : c.tool}</Link> : <span className="mono">{c.tool}</span>}{!c.ok && ` (${t('status.failed')})`}</span>)}</p>}
                {x.error && <p className="small down">{x.error}</p>}
                {x.output && <details><summary className="small">{t('mission.output')}</summary><pre className="mono prewrap well" style={{ margin: 0, maxHeight: 260, overflow: 'auto' }}>{JSON.stringify(x.output, null, 2)}</pre></details>}
              </li>
            ))}
          </ol>
        </div>
      )}
    </Load>
  )
}

function Missions({ focus, setFocus, id, onOpen }: { focus: Focus; setFocus: (f: Focus) => void; id: string | null; onOpen: (id: string) => void }) {
  const t = useTranslations()
  const can = useCan()
  const [goal, setGoal] = useState('')
  const [minutes, setMinutes] = useState('10')
  const start = useWrite<void, Job>((_, b) => api(`${b}/ai/missions`, { body: { goal: goal.trim(), minutes: Number(minutes), focus } }), ['ai/missions', 'jobs'], (j) => { setGoal(''); onOpen(j.id) })
  return (
    <div className="page" style={{ maxWidth: 860 }}>
      <div className="head"><div><h1>{t('mission.title')}</h1><p>{t('mission.text')}</p></div></div>
      {can('ai.use') && can('report.write') && (
        <form className="panel stack" onSubmit={(e) => { e.preventDefault(); start.mutate() }}>
          <Input label={t('mission.goal')} placeholder={t('mission.example')} required minLength={3} maxLength={500} value={goal} onChange={(e) => setGoal(e.target.value)} />
          <FocusPicker value={focus} onChange={setFocus} />
          <Input label={t('form.minutes')} type="number" min={3} max={45} required value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          <ErrorNote error={start.error} />
          <div><Button type="submit" tone="primary" disabled={goal.trim().length < 3 || start.isPending}>{t('mission.start')}</Button></div>
        </form>
      )}
      {id ? <Mission key={id} id={id} /> : <Empty title={t('mission.none')}>{t('mission.noneText')}</Empty>}
    </div>
  )
}

export function Copilot() {
  const t = useTranslations()
  const f = useFormat()
  const status = useWs<AIStatus>('/ai/status')
  const [tab, setTab] = useState<'chat' | 'mission'>('chat')
  const [focus, setFocus] = useState<Focus>({ area: null, scenario_version_id: null })
  const [talk, setTalk] = useState<string | null>(null)
  const [mission, setMission] = useState<string | null>(null)
  const [panel, setPanel] = useState(false)
  const talks = useWs<List<Conversation>>('/ai/conversations?limit=50')
  const missions = useWs<List<Job>>(tab === 'mission' ? '/ai/missions?limit=20' : null)
  const remove = useWrite<string>((id, b) => api(`${b}/ai/conversations/${id}`, { method: 'DELETE' }), ['ai/conversations'])
  return (
    <div className="explorer" style={{ gridTemplateColumns: undefined }}>
      <aside className={panel ? 'open' : ''} aria-label={t('copilot.earlier')}>
        <div className="stack">
          <Tabs label={t('nav.copilot')} value={tab} onChange={setTab} items={[['chat', t('copilot.chat')], ['mission', t('mission.tab')]]} />
          {tab === 'chat' ? (
            <>
              <Button icon="plus" onClick={() => { setTalk(null); setPanel(false) }}>{t('copilot.new')}</Button>
              <ul className="stack tight">{talks.data?.items.map((c) => <li key={c.id} className="row between"><button className="link clip" aria-current={c.id === talk ? 'true' : undefined} style={c.id === talk ? { fontWeight: 600 } : undefined} title={c.title} onClick={() => { setTalk(c.id); setPanel(false) }}>{c.title}</button><Button icon="trash" tone="quiet" aria-label={t('copilot.delete', { name: c.title })} onClick={() => { remove.mutate(c.id); if (c.id === talk) setTalk(null) }} /></li>)}</ul>
              <p className="small muted">{t('copilot.private')}</p>
            </>
          ) : (
            <>
              <ul className="list">{missions.data?.items.map((m) => <li key={m.id}><button className="link" style={m.id === mission ? { fontWeight: 600 } : undefined} onClick={() => { setMission(m.id); setPanel(false) }}>{m.name ?? t('jobs.mission')}</button><div className="small muted">{f.time(m.created_at)}</div></li>)}</ul>
              {status.data && <details><summary>{t('mission.agents')}</summary><ul className="stack tight small">{status.data.agents.map((a) => <li key={a.key}><strong>{a.name}</strong><br /><span className="muted">{a.role}</span></li>)}</ul></details>}
            </>
          )}
        </div>
      </aside>
      <div style={{ minWidth: 0, minHeight: 0, height: '100%', display: 'flex', flexDirection: 'column' }}>
        <div className="phone-only tools"><Button icon="menu" onClick={() => setPanel((x) => !x)}>{t('copilot.earlier')}</Button>{tab === 'mission' && <Pill>{t('mission.tab')}</Pill>}</div>
        <Load of={status} height={300}>
          {(s) => tab === 'chat' ? <Chat key={talk ?? 'new'} id={talk} status={s} onOpen={setTalk} focus={focus} setFocus={setFocus} /> : <div style={{ overflow: 'auto', flex: 1, minHeight: 0 }}><Missions focus={focus} setFocus={setFocus} id={mission ?? missions.data?.items[0]?.id ?? null} onOpen={setMission} /></div>}
        </Load>
      </div>
    </div>
  )
}
