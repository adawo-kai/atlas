import type { Geometry, Position } from 'geojson'
import type { BBox } from './types'

/** Metres per degree of longitude and latitude on the WGS84 ellipsoid at a latitude. Exact enough for shapes the size of a city. */
export function metresPerDegree(lat: number): [number, number] {
  const f = (lat * Math.PI) / 180
  const lonM = 111412.84 * Math.cos(f) - 93.5 * Math.cos(3 * f) + 0.118 * Math.cos(5 * f)
  const latM = 111132.92 - 559.82 * Math.cos(2 * f) + 1.175 * Math.cos(4 * f) - 0.0023 * Math.cos(6 * f)
  return [lonM, latM]
}

const middle = (points: Position[]) => points.reduce((s, p) => s + p[1], 0) / Math.max(1, points.length)

export function lengthOf(points: Position[]): number {
  let total = 0
  for (let i = 1; i < points.length; i++) {
    const [kx, ky] = metresPerDegree((points[i][1] + points[i - 1][1]) / 2)
    total += Math.hypot((points[i][0] - points[i - 1][0]) * kx, (points[i][1] - points[i - 1][1]) * ky)
  }
  return total
}

export function areaOf(ring: Position[]): number {
  const [kx, ky] = metresPerDegree(middle(ring))
  let sum = 0
  for (let i = 0; i < ring.length; i++) {
    const a = ring[i], b = ring[(i + 1) % ring.length]
    sum += (a[0] - ring[0][0]) * (b[1] - ring[0][1]) - (b[0] - ring[0][0]) * (a[1] - ring[0][1])
  }
  return (Math.abs(sum) / 2) * kx * ky
}

/** True when two sides of a closed ring cross. Checked before a shape is sent, so the person sees it while drawing. */
export function crossesItself(points: Position[]): boolean {
  const n = points.length
  const turn = (a: Position, b: Position, c: Position) => Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
  for (let i = 0; i < n; i++)
    for (let j = i + 2; j < n; j++) {
      if (i === 0 && j === n - 1) continue
      const [a, b, c, d] = [points[i], points[i + 1], points[j], points[(j + 1) % n]]
      if (turn(a, b, c) !== turn(a, b, d) && turn(c, d, a) !== turn(c, d, b)) return true
    }
  return false
}

export function bboxOf(geometry: Geometry | null | undefined): BBox | null {
  const box: BBox = [Infinity, Infinity, -Infinity, -Infinity]
  const walk = (c: unknown): void => {
    if (!Array.isArray(c)) return
    if (typeof c[0] === 'number') {
      box[0] = Math.min(box[0], c[0]); box[1] = Math.min(box[1], c[1]); box[2] = Math.max(box[2], c[0]); box[3] = Math.max(box[3], c[1])
    } else c.forEach(walk)
  }
  if (!geometry) return null
  if (geometry.type === 'GeometryCollection') geometry.geometries.forEach((g) => walk((g as { coordinates?: unknown }).coordinates))
  else walk(geometry.coordinates)
  return Number.isFinite(box[0]) ? box : null
}

export const unite = (boxes: (BBox | null)[]): BBox | null => {
  const real = boxes.filter((b): b is BBox => !!b)
  return real.length ? [Math.min(...real.map((b) => b[0])), Math.min(...real.map((b) => b[1])), Math.max(...real.map((b) => b[2])), Math.max(...real.map((b) => b[3]))] : null
}

/** A box with room around it; a single point becomes a few streets. */
export function roomy(b: BBox | null | undefined): BBox | null {
  if (!b) return null
  const x = (b[0] + b[2]) / 2, y = (b[1] + b[3]) / 2, w = Math.max((b[2] - b[0]) * 0.6, 0.0045), h = Math.max((b[3] - b[1]) * 0.6, 0.003)
  return [x - w, y - h, x + w, y + h]
}
