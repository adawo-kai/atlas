import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Cities } from '@/components/screens/cities'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.workspaces') }
}

export default function Page() {
  return <Suspense><Cities /></Suspense>
}
