import type { ReactNode } from 'react'
import { Shell } from '@/components/shell'

export default async function Layout({ children, params }: { children: ReactNode; params: Promise<{ ws: string }> }) {
  return <Shell id={(await params).ws}>{children}</Shell>
}
