import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Register } from '@/components/door'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('auth.register') }
}

export default function Page() {
  return <Suspense><Register /></Suspense>
}
