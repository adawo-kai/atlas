import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Team } from '@/components/screens/team'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.team') }
}

export default function Page() {
  return <Suspense><Team /></Suspense>
}
