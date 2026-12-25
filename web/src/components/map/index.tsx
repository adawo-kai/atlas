'use client'
import dynamic from 'next/dynamic'
import { Loading } from '../ui'

/** The map library is large and needs a browser, so it is loaded only on pages with a map. */
export const CityMap = dynamic(() => import('./CityMap').then((m) => m.CityMap), { ssr: false, loading: () => <Loading height={440} /> })
export type { DrawMode, MapHandle, Picked, View } from './CityMap'
export { BASEMAPS, type Basemap } from './style'
