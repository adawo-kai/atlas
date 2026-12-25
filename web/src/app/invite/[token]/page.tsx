import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Invite } from '@/components/door'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('auth.invitation'), referrer: 'no-referrer' }
}

export default function Page() {
  return <Suspense><Invite /></Suspense>
}
