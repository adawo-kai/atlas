const PATHS = {
  overview: 'M2.5 13.5v-4M6.2 13.5v-8M9.8 13.5V8M13.5 13.5v-11',
  map: 'M2 4l4-1.5 4 1.5 4-1.5v9.5L10 13.5 6 12l-4 1.5zM6 2.5V12M10 4v9.5',
  data: 'M2.5 4c0-1 2.5-1.7 5.5-1.7s5.5.7 5.5 1.7-2.5 1.7-5.5 1.7S2.5 5 2.5 4zM2.5 4v8c0 1 2.5 1.7 5.5 1.7s5.5-.7 5.5-1.7V4M2.5 8c0 1 2.5 1.7 5.5 1.7s5.5-.7 5.5-1.7',
  urban: 'M2 13.5h12M3.5 13.5v-7h4v7M7.5 13.5v-11h5v11M9.5 5h1M9.5 7.5h1M9.5 10h1',
  mobility: 'M4 13.5a1.5 1.5 0 100-3 1.5 1.5 0 000 3zM12 5.5a1.5 1.5 0 100-3 1.5 1.5 0 000 3zM12 5.500v2a1.5 1.5 0 01-1.5 1.500h-5A1.5 1.5 0 004 10.5',
  environment: 'M8 14V7M8 9.500C5 9.5 3 7.5 3 4c3 0 5 1.5 5 4M8 7.500C8 4.5 10 2.5 13 2.500c0 3.5-2 5.5-5 5.5',
  scenarios: 'M8 2v4M8 6L3.5 10v3.500M8 6l4.5 4v3.500M1.8 12l1.7 1.700L5.2 12M10.8 12l1.7 1.7 1.7-1.7',
  history: 'M2.5 8a5.5 5.5 0 101.7-4M2.5 2.500V5H5M8 5v3l2 1.5',
  copilot: 'M2.5 3.500h11v7.500H7L4 13.500V11H2.500zM5.5 6.300h5M5.5 8.500h3',
  reports: 'M4 2h5.500L12.5 5v9H4zM9.5 2v3h3M6 8h4.500M6 10.500h4.5',
  team: 'M6 7.500a2.3 2.3 0 100-4.6 2.3 2.3 0 000 4.600zM1.8 13c.3-2.3 2-3.7 4.2-3.700s3.9 1.4 4.2 3.700M10.5 7.300a2 2 0 100-4M11.8 9.600c1.4.4 2.2 1.6 2.4 3.4',
  settings: 'M2 5h7M12 5h2M2 11h2M7 11h7M10.5 6.500a1.5 1.5 0 100-3 1.5 1.5 0 000 3zM5.5 12.500a1.5 1.5 0 100-3 1.5 1.5 0 000 3z',
  bell: 'M4 11V7a4 4 0 018 0v4l1 1.500H3zM6.7 14h2.6', user: 'M8 8a2.7 2.7 0 100-5.400A2.7 2.7 0 008 8zM2.8 14c.4-2.7 2.4-4.2 5.2-4.200s4.8 1.5 5.2 4.2',
  menu: 'M2.5 4.500h11M2.5 8h11M2.5 11.500h11', close: 'M4 4l8 8M12 4l-8 8', down: 'M4.5 6.500L8 10l3.5-3.5', up: 'M4.5 9.500L8 6l3.5 3.5', plus: 'M8 3v10M3 8h10', more: 'M3.5 8h.01M8 8h.01M12.5 8h.01',
  ruler: 'M2 10.500L10.5 2 14 5.5 5.5 14zM5 7.500L6.5 9M7.5 5L9 6.5', area: 'M3 5l6-2 4 5-3 5-6-1zM3 5h.01M9 3h.01M13 8h.01M10 13h.01M4 12h.01', cube: 'M8 2l5 2.800v6L8 14l-5-3.200v-6zM3 4.800L8 8l5-3.200M8 8v6',
  undo: 'M6 3L3 6l3 3M3 6h6.500a3.5 3.5 0 010 7H6', redo: 'M10 3l3 3-3 3M13 6H6.500a3.5 3.5 0 000 7H10',
  save: 'M4 2.500h8v11L8 10.5 4 13.500z', trash: 'M3 4.500h10M6 4.500V3h4v1.500M4.5 4.500l.500 9h6l.500-9', pen: 'M3 13l.700-3L10.5 3.200l2.3 2.300L6 12.300z', layers: 'M8 2l6 3.3-6 3.3-6-3.300zM2.5 8.500L8 11.500l5.5-3M2.5 11L8 14l5.5-3',
  target: 'M8 13a5 5 0 100-10 5 5 0 000 10zM8 1.500V4M8 12v2.500M1.5 8H4M12 8h2.5', download: 'M8 2.500v7.500M5 7.500L8 10.500l3-3M3 13.500h10', check: 'M3 8.500l3.5 3.500L13 4.5',
} as const
export type IconName = keyof typeof PATHS

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={name === 'more' ? 2.4 : 1.4} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  )
}

/** The mark: a city block cut by a diagonal street. */
export const Mark = ({ size = 20 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 20 20" aria-hidden="true">
    <path fill="#1b6c80" d="M1 1h11.200L1 12.200zM19 7.800V19H7.800z" />
    <path fill="#131416" d="M15.5 1H19v3.500L4.5 19H1v-3.500z" />
  </svg>
)
