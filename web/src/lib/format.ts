import { useLocale } from 'next-intl'
import { useMemo } from 'react'
import type { Units } from './types'
import { useMe } from './hooks'

const NAMES: Record<string, [string, string]> = {
  m2: ['m²', 'м²'], ha: ['ha', 'га'], km2: ['km²', 'км²'], m: ['m', 'м'], km: ['km', 'км'], min: ['min', 'мин'], per_ha: ['per ha', 'на га'], per_km2: ['per km²', 'на км²'], pp: ['pp', 'п. п.'],
  ft2: ['ft²', 'фут²'], ac: ['ac', 'акр'], mi2: ['mi²', 'миль²'], ft: ['ft', 'фут'], mi: ['mi', 'миль'], per_ac: ['per ac', 'на акр'],
}

export function makeFormat(locale: string, units: Units) {
  const name = (u: string) => NAMES[u]?.[locale === 'ru' ? 1 : 0] ?? ''
  const number = (v: number, digits = 0) => new Intl.NumberFormat(locale, { minimumFractionDigits: 0, maximumFractionDigits: digits }).format(v)
  const fixed = (v: number, digits: number) => new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v)
  const parts = (v: number, unit: string): [string, string] => {
    const a = Math.abs(v)
    if (units === 'imperial') {
      if (unit === 'm2') return a >= 2_589_988 ? [fixed(v / 2_589_988.11, 2), name('mi2')] : a >= 4046.86 ? [fixed(v / 4046.856, 1), name('ac')] : [number(v * 10.7639), name('ft2')]
      if (unit === 'm') return a >= 1609.34 ? [fixed(v / 1609.344, 2), name('mi')] : [number(v * 3.28084), name('ft')]
      if (unit === 'per_ha') return [number(v / 2.47105, 2), name('per_ac')]
    }
    if (unit === 'm2') return a >= 1e7 ? [fixed(v / 1e6, 2), name('km2')] : a >= 1e4 ? [fixed(v / 1e4, a >= 1e5 ? 1 : 2), name('ha')] : [number(v), name('m2')]
    if (unit === 'm') return a >= 1000 ? [fixed(v / 1000, 2), name('km')] : [number(v), name('m')]
    if (unit === 'degree') return [v.toFixed(5), ''] // a metre or so, with a point in every language: this is what maps accept
    if (unit === 'pct') return [fixed(v, 1), '%']
    if (unit === 'pp') return [fixed(v, a > 0 && a < 0.1 ? 2 : 1), name('pp')]
    if (unit === 'min') return [number(v, 1), name('min')]
    if (unit === 'per_ha') return [number(v, 2), name(unit)]
    if (unit === 'ratio' || unit === 'count_of') return [fixed(v, 2), '']
    return [number(v, Number.isInteger(v) ? 0 : 2), name(unit)]
  }
  const quantity = (v: number | null | undefined, unit: string, signed = false) => {
    if (v === null || v === undefined || !Number.isFinite(v)) return '–'
    const [n, u] = parts(v, unit)
    const text = n.replace(/^-/, '−')
    return `${signed && v > 0 ? '+' : ''}${text}${u === '%' ? (locale === 'ru' ? '\u00a0%' : '%') : u ? `\u00a0${u}` : ''}`
  }
  const day = (v: string | null | undefined) => (v ? new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(v.length === 10 ? `${v}T00:00:00Z` : v)) : '–')
  return { number, quantity, parts, day }
}

export function useFormat() {
  const locale = useLocale()
  const { data } = useMe()
  const units = data?.user.units ?? 'metric'
  const zone = data?.user.timezone
  return useMemo(() => {
    const f = makeFormat(locale, units)
    const time = (v: string | null | undefined) => (v ? new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: zone && zone !== 'UTC' ? zone : undefined }).format(new Date(v)) : '–')
    // The demonstration city stores the ISO code of its country; people type a name.
    const place = (w: { city: string; country: string | null }) => [w.city, w.country && /^[A-Z]{2}$/.test(w.country) ? new Intl.DisplayNames(locale, { type: 'region' }).of(w.country) : w.country].filter(Boolean).join(', ')
    return { ...f, time, place, locale, units }
  }, [locale, units, zone])
}
