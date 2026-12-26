import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createTranslator } from 'next-intl'
import { describe, expect, it } from 'vitest'
import { messagesFor, STRINGS } from './strings'

const files = readdirSync('src', { recursive: true, encoding: 'utf-8' }).filter((f) => /\.tsx?$/.test(f) && !/strings|\.test\./.test(f)).map((f) => readFileSync(join('src', f), 'utf-8'))
// Names of permissions look like keys of texts but are not.
const code = files.join('\n').replace(/(?:can|includes)\('[a-z.]+'\)/g, '')
const keys = Object.keys(STRINGS)

describe('texts of the interface', () => {
  it('has a text for every key used in the code', () => {
    const groups = new Set(keys.map((k) => k.split('.')[0]))
    const used = [...code.matchAll(/'([a-z]+\.[A-Za-z0-9_]+)'/g)].map((m) => m[1]).filter((k) => groups.has(k.split('.')[0]))
    expect([...new Set(used)].filter((k) => !STRINGS[k])).toEqual([])
    const families = [...code.matchAll(/t\(`([a-z]+\.[A-Za-z_]*)\$\{/g)].map((m) => m[1])
    expect([...new Set(families)].filter((p) => !keys.some((k) => k.startsWith(p)))).toEqual([])
  })
  it('has no text that nothing uses', () => {
    const prefixes = [...code.matchAll(/t(?:\.has)?\(`([a-z]*\.?[A-Za-z_]*)\$\{/g)].map((m) => m[1]).filter(Boolean)
    const literal = (k: string) => code.includes(`'${k}'`) || code.includes(`"${k}"`)
    expect(keys.filter((k) => !literal(k) && !prefixes.some((p) => k.startsWith(p)) && !['mobility.text', 'urban.text', 'environment.text'].includes(k))).toEqual([])
  })
  it.each(['en', 'ru'] as const)('every %s message can be formatted', (locale) => {
    const problems: string[] = []
    const t = createTranslator({ locale, messages: messagesFor(locale), onError: (e) => problems.push(e.message) }) as (k: string, v: Record<string, string | number>) => string
    const values = { n: 3, now: 'x', name: 'A', from: 1, to: 2, total: 9, date: 'd', by: 'b', email: 'e', role: 'r', what: 'w', title: 't', model: 'm', v: '1', pct: 5, id: '1', datasets: 2, features: 1200, input: 1, output: 2, minutes: 10, share: 40, gain: 1200, pupils: 900, places: 600, load: 150, lines: '1, 2' }
    for (const k of keys) expect(t(k, values)).not.toMatch(/[{}]/)
    expect(problems).toEqual([])
  })
  it('puts the same values into both languages', () => {
    const names = (s: string) => [...new Set([...s.matchAll(/\{(\w+)/g)].map((m) => m[1]).filter((x) => !['one', 'few', 'many', 'other'].includes(x)))].sort().join()
    expect(keys.filter((k) => names(STRINGS[k][0]) !== names(STRINGS[k][1]))).toEqual([])
  })
  it('has no Russian text among English and the other way round', () => {
    expect(keys.filter((k) => /[а-яё]/i.test(STRINGS[k][0]) && k !== 'auth.switchLanguage')).toEqual([])
    expect(keys.filter((k) => STRINGS[k][0] === STRINGS[k][1] && /[a-z]{4}/i.test(STRINGS[k][0]))).toEqual(['map.base_positron', 'map.base_osm', 'activity.system'])
  })
})
