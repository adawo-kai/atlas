'use client'
import { useLocale, useTranslations } from 'next-intl'
import Image from 'next/image'
import Link from 'next/link'
import { useState } from 'react'
import { useMe } from '@/lib/hooks'
import { CityCanvas, METRES_PER_MINUTE, type City } from './city'
import { LanguageSwitch } from './door'
import { Mark } from './icons'

/** The live part of the front page: the same measure as in the product, for the real centre of Bishkek. */
function WalkMap() {
  const t = useTranslations()
  const locale = useLocale()
  const [minutes, setMinutes] = useState(5)
  const [city, setCity] = useState<City | null>(null)
  const n = (v: number) => new Intl.NumberFormat(locale).format(v)
  const near = city ? city.buildings.filter((b) => b[0] >= 0 && b[0] <= minutes * METRES_PER_MINUTE).length : 0
  return (
    <div className="walk">
      <div className="walk-map" role="img" aria-label={t('landing.mapLabel')}><CityCanvas minutes={minutes} cover onLoad={setCity} /></div>
      <div className="walk-panel">
        <label htmlFor="walk">{t('landing.slider', { n: minutes })}</label>
        <input id="walk" type="range" min={1} max={15} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
        <p aria-live="polite">{city ? <><strong>{n(near)}</strong> {t('landing.near', { total: n(city.buildings.length), pct: Math.round((100 * near) / city.buildings.length) })}</> : ' '}</p>
      </div>
    </div>
  )
}

const PARTS = ['explorer', 'scenario', 'copilot', 'report'] as const

export function Landing() {
  const t = useTranslations()
  const locale = useLocale()
  const signedIn = !!useMe().data
  const start = signedIn ? <Link className="btn primary big" href="/w">{t('landing.open')}</Link> : <Link className="btn primary big" href="/register">{t('landing.start')}</Link>
  return (
    <div className="landing">
      <header><Link className="row" style={{ fontWeight: 600, fontSize: 16 }} href="/"><Mark />ATLAS</Link><nav className="row" style={{ gap: 20 }} aria-label={t('nav.main')}><LanguageSwitch />{!signedIn && <Link className="link" href="/login">{t('auth.login')}</Link>}</nav></header>
      <main>
        <section className="hero">
          <div><h1>{t('landing.title')}</h1></div>
          <div className="stack"><p className="lead">{t('landing.lead')}</p><div className="row wrap">{start}</div></div>
        </section>
        <WalkMap />
        <p className="under muted">{t('landing.mapNote')}</p>
        {PARTS.map((k) => (
          <section key={k} className={`part ${k}`}>
            <div className="stack"><h2>{t(`landing.${k}`)}</h2><p>{t(`landing.${k}Text`)}</p></div>
            <Image src={`/shots/${locale}-${k}.webp`} alt={t(`landing.${k}Alt`)} width={1440} height={900} sizes="(max-width: 900px) 100vw, 66vw" />
          </section>
        ))}
        <section className="facts-wide">
          <h2>{t('landing.limits')}</h2>
          <ul>{(['limit1', 'limit2', 'limit3', 'limit4'] as const).map((k) => <li key={k}><strong>{t(`landing.${k}`)}</strong><p>{t(`landing.${k}Text`)}</p></li>)}</ul>
        </section>
        <section className="last"><h2>{t('landing.last')}</h2>{start}</section>
      </main>
      <footer className="muted"><span>ATLAS</span><span>{t('landing.credit')} <a className="link" href="https://www.openstreetmap.org/copyright" rel="noreferrer noopener" target="_blank">OpenStreetMap</a></span></footer>
    </div>
  )
}
