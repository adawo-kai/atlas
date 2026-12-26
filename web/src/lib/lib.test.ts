import { describe, expect, it } from 'vitest'
import { areaOf, bboxOf, crossesItself, lengthOf } from './geo'
import { makeFormat } from './format'
import { scaleOf } from './scale'
import type { Geo } from './types'
import { safeNext } from './go'

describe('measuring on the map', () => {
  // Reference values: pyproj Geod(ellps="WGS84") near Bishkek.
  it('measures length within 0.1 % of the ellipsoid', () => {
    expect(lengthOf([[74.6, 42.87], [74.61, 42.87]]) / REF.east).toBeCloseTo(1, 3)
    expect(lengthOf([[74.6, 42.87], [74.6, 42.88]]) / REF.north).toBeCloseTo(1, 3)
  })
  it('measures area within 0.1 % and ignores direction', () => {
    const ring: [number, number][] = [[74.6, 42.87], [74.61, 42.87], [74.61, 42.88], [74.6, 42.88]]
    expect(areaOf(ring) / REF.area).toBeCloseTo(1, 3)
    expect(areaOf([...ring].reverse())).toBeCloseTo(areaOf(ring), 3)
  })
  it('sees an outline that crosses itself', () => {
    expect(crossesItself([[0, 0], [1, 1], [1, 0], [0, 1]])).toBe(true)
    expect(crossesItself([[0, 0], [1, 0], [1, 1], [0, 1]])).toBe(false)
  })
  it('finds the box of a shape', () => expect(bboxOf({ type: 'LineString', coordinates: [[2, 5], [1, 7]] })).toEqual([1, 5, 2, 7]))
})
const REF = { east: 817.127, north: 1110.903, area: 907675 }

describe('numbers', () => {
  const en = makeFormat('en', 'metric'), ru = makeFormat('ru', 'metric'), us = makeFormat('en', 'imperial')
  it('chooses a readable unit', () => {
    expect(en.quantity(12345678, 'm2')).toBe('12.35\u00a0km²')
    expect(en.quantity(1234567, 'm2')).toBe('123.5\u00a0ha')
    expect(en.quantity(23456, 'm2')).toBe('2.35\u00a0ha')
    expect(ru.quantity(850.4, 'm')).toBe('850\u00a0м')
    expect(ru.quantity(42.55, 'pct')).toMatch(/^42,[56]\u00a0%$/)
  })
  it('converts to imperial', () => {
    expect(us.quantity(1609.344, 'm')).toBe('1.00\u00a0mi')
    expect(us.quantity(4046.856 * 3, 'm2')).toBe('3.0\u00a0ac')
  })
  it('signs differences and does not invent a missing value', () => {
    expect(en.quantity(2.5, 'pp', true)).toBe('+2.5\u00a0pp')
    expect(en.quantity(-2.5, 'pp', true)).toBe('−2.5\u00a0pp')
    expect(en.quantity(null, 'pct')).toBe('–')
  })
})

describe('colours of a result', () => {
  const geo = (scale: string, values: (number | string)[], extra = {}) => ({ type: 'FeatureCollection', scale, unit: '', title: 'x', ...extra, features: values.map((value) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { value } })) }) as unknown as Geo
  it('puts the largest value into the darkest class', () => {
    const s = scaleOf(geo('share', [0, 37, 88]))
    expect(s.color(88)).toBe(s.legend.at(-1)!.color)
    expect(s.color(0)).toBe(s.legend[0].color)
  })
  it('separates loss from gain', () => {
    const s = scaleOf(geo('diverging', [-2, 0.2, 2]))
    expect(new Set([s.color(-2), s.color(-0.1), s.color(0.1), s.color(2)]).size).toBe(4)
  })
})

describe('address to return to after signing in', () => {
  it('stays inside the site', () => {
    expect(safeNext('/w/1/map')).toBe('/w/1/map')
    for (const bad of ['//evil.example', '/\\evil.example', 'https://evil.example', 'javascript:alert(1)', null, '/a\nb']) expect(safeNext(bad)).toBe('/w')
  })
})

it('writes a coordinate so that a map accepts it', () => {
  for (const locale of ['en', 'ru']) expect(makeFormat(locale, 'metric').quantity(42.8556, 'degree')).toBe('42.85560')
})
