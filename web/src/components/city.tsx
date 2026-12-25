'use client'
import { useEffect, useRef, useState } from 'react'

export interface City { width: number; height: number; buildings: [number, number[]][]; parks: number[][] }
let loading: Promise<City> | null = null
/** The prepared map of the centre of the demonstration city (backend/atlas/demo/landing.py). */
export const loadCity = () => (loading ??= fetch('/landing.json').then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status))))).catch((e) => { loading = null; throw e }))
export const METRES_PER_MINUTE = 80

const NEAR = '#1b6c80', FAR = '#d9d4ca', PARK = '#a9cfae', GROUND = '#f3f4f2'

export function CityCanvas({ minutes, cover, onLoad }: { minutes: number; cover?: boolean; onLoad?: (c: City) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [city, setCity] = useState<City | null>(null)
  const done = useRef(onLoad)
  useEffect(() => { done.current = onLoad })
  useEffect(() => { let gone = false; loadCity().then((c) => { if (!gone) { setCity(c); done.current?.(c) } }).catch(() => {}); return () => { gone = true } }, [])
  useEffect(() => {
    const el = canvas.current
    if (!el || !city) return
    const draw = () => {
      const w = el.clientWidth, h = el.clientHeight, ratio = Math.min(2, window.devicePixelRatio || 1)
      if (!w || !h) return
      el.width = Math.round(w * ratio); el.height = Math.round(h * ratio)
      const c = el.getContext('2d')!
      const k = (cover ? Math.max(w / city.width, h / city.height) : w / city.width) * ratio
      c.fillStyle = GROUND; c.fillRect(0, 0, el.width, el.height)
      c.setTransform(k, 0, 0, k, (el.width - city.width * k) / 2, (el.height - city.height * k) / 2)
      const fill = (rings: Iterable<number[]>, color: string) => {
        c.beginPath()
        for (const r of rings) { c.moveTo(r[0], r[1]); for (let i = 2; i < r.length; i += 2) c.lineTo(r[i], r[i + 1]); c.closePath() }
        c.fillStyle = color; c.fill()
      }
      fill(city.parks, PARK)
      const limit = minutes * METRES_PER_MINUTE
      const near = (b: [number, number[]]) => b[0] >= 0 && b[0] <= limit
      fill(city.buildings.filter((b) => !near(b)).map((b) => b[1]), FAR)
      fill(city.buildings.filter(near).map((b) => b[1]), NEAR)
      c.setTransform(1, 0, 0, 1, 0, 0)
    }
    draw()
    const watch = new ResizeObserver(draw)
    watch.observe(el)
    return () => watch.disconnect()
  }, [city, minutes, cover])
  return <canvas ref={canvas} style={{ display: 'block', width: '100%', height: '100%', background: GROUND }} />
}
