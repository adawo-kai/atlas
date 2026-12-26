'use client'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocale, useTranslations } from 'next-intl'
import Link from 'next/link'
import { useParams, useRouter, useSearchParams } from 'next/navigation'
import { useState, type FormEvent, type ReactNode } from 'react'
import { api, ApiError } from '@/lib/api'
import { safeNext } from '@/lib/go'
import { useErrorText, useMe } from '@/lib/hooks'
import type { Me } from '@/lib/types'
import { CityCanvas } from './city'
import { Mark } from './icons'
import { setLocale } from './shell'
import { Button, ErrorNote, Input, Loading } from './ui'

export function LanguageSwitch() {
  const t = useTranslations()
  const locale = useLocale()
  const router = useRouter()
  const other = locale === 'ru' ? 'en' : 'ru'
  return <button className="link" lang={other} aria-label={t('auth.switchLanguage')} onClick={() => { setLocale(other); router.refresh() }}>{other === 'ru' ? 'Русский' : 'English'}</button>
}

function Door({ title, text, children }: { title: string; text?: ReactNode; children: ReactNode }) {
  return (
    <main className="door">
      <section>
        <div className="stack" style={{ gap: 24 }}>
          <div className="row between"><Link className="row" style={{ fontWeight: 600 }} href="/"><Mark />ATLAS</Link><LanguageSwitch /></div>
          <div className="stack tight"><h1>{title}</h1>{text && <p className="muted">{text}</p>}</div>
          {children}
        </div>
      </section>
      <figure aria-hidden="true"><CityCanvas minutes={8} cover /></figure>
    </main>
  )
}


function useEnter(to: string) {
  const router = useRouter()
  const client = useQueryClient()
  return (me: Me) => { client.clear(); client.setQueryData(['me'], me); setLocale(me.user.locale); router.replace(to); router.refresh() }
}
const read = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); return Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string> }

export function Login() {
  const t = useTranslations()
  const search = useSearchParams()
  const next = safeNext(search.get('next'))
  const enter = useEnter(next)
  // The second step appears when the server asks for it: the password was right and the account has two-step sign-in.
  const [second, setSecond] = useState(false)
  const login = useMutation({
    mutationFn: ({ code, ...body }: Record<string, string>) => api<Me>('/auth/login', { body: code ? { ...body, code } : body }), onSuccess: enter,
    onError: (e) => { if (e instanceof ApiError && e.code === 'code_required') setSecond(true) },
  })
  const asked = login.error instanceof ApiError && login.error.code === 'code_required'
  return (
    <Door title={t(second ? 'twoStep.title' : 'auth.login')} text={second ? t('twoStep.enter') : undefined}>
      <form className="stack" onSubmit={(e) => login.mutate(read(e))}>
        <div className="stack" hidden={second}>
          <Input label={t('auth.email')} name="email" type="email" autoComplete="username" required autoFocus />
          <Input label={t('auth.password')} name="password" type="password" autoComplete="current-password" required />
        </div>
        {second && <Input label={t('twoStep.code')} name="code" autoComplete="one-time-code" required maxLength={40} hint={t('twoStep.codeOrRecovery')} autoFocus />}
        {!asked && <ErrorNote error={login.error} />}
        <Button type="submit" tone="primary" className="big" disabled={login.isPending}>{t('auth.login')}</Button>
        {second ? <p><button type="button" className="link" onClick={() => { setSecond(false); login.reset() }}>{t('common.back')}</button></p> : <><p>{t('auth.noAccount')} <Link className="link" href={next === '/w' ? '/register' : `/register?next=${encodeURIComponent(next)}`}>{t('auth.register')}</Link></p>
        <p className="small muted">{t('auth.forgot')}</p></>}
      </form>
    </Door>
  )
}

function RegisterForm({ invitation, email }: { invitation?: string; email?: string }) {
  const t = useTranslations()
  const locale = useLocale()
  const text = useErrorText()
  const next = safeNext(useSearchParams().get('next'))
  const enter = useEnter(invitation ? '/w' : next === '/w' ? '/start' : next)
  const register = useMutation({ mutationFn: (body: Record<string, string>) => api<Me>('/auth/register', { body: { ...body, email: email ?? body.email, locale, ...(invitation ? { invitation } : {}) } }), onSuccess: enter })
  const weak = register.error instanceof ApiError && register.error.code === 'password_is_email' ? text(register.error) : undefined
  return (
    <form className="stack" onSubmit={(e) => register.mutate(read(e))}>
      <Input label={t('auth.name')} name="name" autoComplete="name" required maxLength={120} autoFocus />
      <Input label={t('auth.email')} name="email" type="email" autoComplete="username" required defaultValue={email} disabled={!!email} />
      <Input label={t('auth.password')} name="password" type="password" autoComplete="new-password" required minLength={10} maxLength={200} hint={t('auth.passwordHint')} error={weak} />
      {!weak && <ErrorNote error={register.error} />}
      <Button type="submit" tone="primary" className="big" disabled={register.isPending}>{t('auth.register')}</Button>
    </form>
  )
}

export function Register() {
  const t = useTranslations()
  return <Door title={t('auth.registerTitle')} text={t('auth.registerText')}><RegisterForm /><p>{t('auth.haveAccount')} <Link className="link" href="/login">{t('auth.login')}</Link></p></Door>
}

export function Invite() {
  const t = useTranslations()
  const router = useRouter()
  const client = useQueryClient()
  const { token } = useParams<{ token: string }>()
  const me = useMe()
  const found = useQuery({ queryKey: ['invitation', token], queryFn: () => api<{ organization: string; email: string; role: string; has_account: boolean }>(`/invitations/${encodeURIComponent(token)}`), retry: false })
  const accept = useMutation({ mutationFn: () => api<Me>(`/invitations/${encodeURIComponent(token)}/accept`, { method: 'POST' }), onSuccess: (r) => { client.setQueryData(['me'], r); router.replace('/w') } })
  const x = found.data
  return (
    <Door title={x ? t('auth.invited', { name: x.organization }) : t('auth.invitation')} text={x && t('auth.invitedAs', { role: t(`role.${x.role}`), email: x.email })}>
      {found.error ? <ErrorNote error={found.error} /> : !x || me.isPending ? <Loading height={120} /> : me.data ? (
        me.data.user.email === x.email ? <div className="stack"><ErrorNote error={accept.error} /><Button tone="primary" className="big" disabled={accept.isPending} onClick={() => accept.mutate()}>{t('auth.accept')}</Button></div>
          : <p className="note warning">{t('auth.otherAccount', { email: me.data.user.email })}</p>
      ) : x.has_account ? <Link className="btn primary big" href={`/login?next=${encodeURIComponent(`/invite/${token}`)}`}>{t('auth.loginToAccept')}</Link> : <RegisterForm invitation={token} email={x.email} />}
    </Door>
  )
}
