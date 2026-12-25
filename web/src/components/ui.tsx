'use client'
import { useTranslations } from 'next-intl'
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react'
import { useErrorText } from '@/lib/hooks'
import type { Job } from '@/lib/types'
import { Icon, type IconName } from './icons'

export function Button({ icon, tone = '', children, className = '', ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { icon?: IconName; tone?: '' | 'primary' | 'danger' | 'quiet' }) {
  return (
    <button type="button" {...rest} className={`btn ${tone} ${children ? '' : 'icon'} ${className}`}>
      {icon && <Icon name={icon} />}
      {children}
    </button>
  )
}

interface FieldProps { label: string; hint?: ReactNode; error?: string }
function Wrap({ label, hint, error, id, children }: FieldProps & { id: string; children: ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="small muted">{hint}</p>}
      {error && <p id={`${id}-error`} className="small down">{error}</p>}
    </div>
  )
}
const described = (id: string, p: FieldProps) => [p.hint && `${id}-hint`, p.error && `${id}-error`].filter(Boolean).join(' ') || undefined

export function Input({ label, hint, error, ...rest }: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId()
  return <Wrap {...{ label, hint, error, id }}><input className="input" {...rest} id={id} aria-invalid={error ? true : undefined} aria-describedby={described(id, { label, hint, error })} /></Wrap>
}
export function Area({ label, hint, error, ...rest }: FieldProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId()
  return <Wrap {...{ label, hint, error, id }}><textarea className="input" {...rest} id={id} aria-describedby={described(id, { label, hint, error })} /></Wrap>
}
export function Select({ label, hint, error, options, ...rest }: FieldProps & SelectHTMLAttributes<HTMLSelectElement> & { options: [string, string][] }) {
  const id = useId()
  return (
    <Wrap {...{ label, hint, error, id }}>
      <select className="input" {...rest} id={id} aria-describedby={described(id, { label, hint, error })}>
        {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
    </Wrap>
  )
}

export const Pill = ({ tone = '', children }: { tone?: '' | 'positive' | 'negative' | 'warning'; children: ReactNode }) => <span className={`pill ${tone}`}>{children}</span>

export function JobPill({ status }: { status: Job['status'] }) {
  const t = useTranslations()
  return <Pill tone={status === 'failed' ? 'negative' : status === 'succeeded' ? 'positive' : ''}>{t(`status.${status}`)}</Pill>
}

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  const text = useErrorText()
  const t = useTranslations()
  if (!error) return null
  return (
    <div className="note negative row between" role="alert">
      <span>{text(error)}</span>
      {retry && <button className="link" onClick={retry}>{t('common.retry')}</button>}
    </div>
  )
}

export const Empty = ({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) => (
  <div className="empty">
    <h3>{title}</h3>
    {children && <p>{children}</p>}
    {action}
  </div>
)

export const Loading = ({ height = 160 }: { height?: number }) => <div className="skeleton" style={{ height }} aria-busy="true" />

/** One place for the three states of anything that is read from the server. */
export function Load<T>({ of, height, children }: { of: { data: T | undefined; error: unknown; refetch: () => unknown }; height?: number; children: (data: T) => ReactNode }) {
  if (of.data !== undefined) return children(of.data)
  return of.error ? <ErrorNote error={of.error} retry={() => void of.refetch()} /> : <Loading height={height} />
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  return (
    <dialog ref={ref} aria-labelledby={id} onClose={onClose} style={wide ? { width: 'min(760px, calc(100vw - 32px))' } : undefined}
      onClick={(e) => e.target === ref.current && window.getSelection()?.isCollapsed && ref.current?.close()}>
      <div>
        <h2 id={id}>{title}</h2>
        {children}
      </div>
    </dialog>
  )
}

/** Asks before something is deleted. With `match` the name must be typed. */
export function Confirm({ title, text, match, action, onConfirm, onClose, pending, error }: { title: string; text: ReactNode; match?: string; action: string; onConfirm: () => void; onClose: () => void; pending?: boolean; error?: unknown }) {
  const t = useTranslations()
  const [typed, setTyped] = useState('')
  return (
    <Dialog title={title} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); onConfirm() }}>
        <p>{text}</p>
        {match && <Input label={t('common.typeName', { name: match })} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" autoFocus />}
        <ErrorNote error={error} />
        <div className="foot">
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" tone="danger" disabled={pending || (!!match && typed !== match)}>{action}</Button>
        </div>
      </form>
    </Dialog>
  )
}

/** A menu under its button. The browser closes it on Escape and on a click elsewhere. */
export function Menu({ label, icon, text, align = 'left', children, className = '', badge }: { label: string; icon?: IconName; text?: ReactNode; align?: 'left' | 'right'; children: (close: () => void) => ReactNode; className?: string; badge?: number }) {
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const pop = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const close = () => document.getElementById(id)?.hidePopover()
  const place = () => {
    const b = button.current!.getBoundingClientRect(), p = pop.current!
    p.style.top = `${b.bottom + 4}px`
    if (align === 'right') { p.style.right = `${Math.max(8, window.innerWidth - b.right)}px`; p.style.left = 'auto' } else p.style.left = `${b.left}px`
  }
  return (
    <>
      <button ref={button} type="button" className={`btn quiet ${text ? '' : 'icon'} ${className}`} aria-label={text ? undefined : badge ? `${label}: ${badge}` : label} aria-expanded={open} popoverTarget={id} title={text ? undefined : label}>
        {icon && <Icon name={icon} />}
        {text && <span className="clip">{text}</span>}
        {text && <Icon name="down" size={12} />}
        {!!badge && <span className="count">{badge}</span>}
      </button>
      <div ref={pop} id={id} popover="auto" className="pop" onToggle={(e) => { const now = e.newState === 'open'; if (now) place(); setOpen(now) }}>
        {open && children(close)}
      </div>
    </>
  )
}

const Toasts = createContext<(text: string, bad?: boolean) => void>(() => {})
export const useToast = () => useContext(Toasts)
export function ToastHost({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; text: string; bad?: boolean }[]>([])
  const say = useCallback((text: string, bad?: boolean) => {
    const id = Date.now() + Math.random()
    setItems((x) => [...x.slice(-2), { id, text, bad }])
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), bad ? 8000 : 4000)
  }, [])
  return (
    <Toasts value={say}>
      {children}
      <div className="toast" role="status">{items.map((i) => <div key={i.id} className={i.bad ? 'bad' : ''}>{i.text}</div>)}</div>
    </Toasts>
  )
}

export function Tabs<K extends string>({ value, onChange, items, label }: { value: K; onChange: (k: K) => void; items: [K, string][]; label: string }) {
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {items.map(([k, text]) => <button key={k} type="button" role="tab" aria-selected={k === value} onClick={() => onChange(k)}>{text}</button>)}
    </div>
  )
}

export const Progress = ({ value, label }: { value: number; label: string }) => (
  <div className="bar" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} aria-label={label}><i style={{ width: `${Math.max(3, value)}%` }} /></div>
)
