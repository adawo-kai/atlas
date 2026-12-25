'use client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { ToastHost } from '@/components/ui'
import { ApiError } from '@/lib/api'

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({
      defaultOptions: { queries: { staleTime: 15_000, refetchOnWindowFocus: true, retry: (n, e) => n < 2 && e instanceof ApiError && (e.status === 0 || e.status >= 502) } },
    }),
  )
  return <QueryClientProvider client={client}><ToastHost>{children}</ToastHost></QueryClientProvider>
}
