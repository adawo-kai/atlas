'use client'
import { useMutation, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useTranslations } from 'next-intl'
import { useParams } from 'next/navigation'
import { useCallback, useState } from 'react'
import { api, ApiError } from './api'
import type { Area, Dataset, Job, Layer, List, Me, Run, Scenario, Workspace } from './types'

export const useMe = () => useQuery({ queryKey: ['me'], queryFn: () => api<Me>('/auth/me'), staleTime: 60_000, retry: false })
export const useWsId = () => useParams<{ ws: string }>().ws
/** Address of the open workspace in the API. */
export const useBase = () => `/workspaces/${useWsId()}`

/** Read something of the open workspace. The path is the cache key, so writes refresh by prefix. */
export function useWs<T>(path: string | null, options: { every?: (data: T | undefined) => number | false } = {}) {
  const id = useWsId()
  return useQuery({
    queryKey: ['ws', id, ...(path ?? 'off').split(/[/?]/).filter(Boolean)],
    queryFn: ({ signal }) => api<T>(`/workspaces/${id}${path}`, { signal }),
    enabled: path !== null,
    refetchInterval: options.every ? (q) => options.every!(q.state.data as T | undefined) : false,
  })
}
export const useWorkspace = () => useWs<Workspace>('')
export const useCan = () => {
  const { data } = useWorkspace()
  return useCallback((permission: string) => !!data?.permissions.includes(permission), [data])
}
export const useLayers = () => useWs<{ items: Layer[] }>('/layers')
export const useAreas = () => useWs<{ items: Area[] }>('/areas')
export const useScenarios = () => useWs<{ items: Scenario[] }>('/scenarios')
const busy = (j: Job | null | undefined) => j?.status === 'queued' || j?.status === 'running'
export const useDatasets = () => useWs<{ items: Dataset[] }>('/datasets', { every: (d) => (d?.items.some((x) => busy(x.job)) ? 1500 : false) })
/** A result; asks again until the calculation is finished. */
export const useRun = (id: string | null) => useWs<Run>(id && `/analyses/${id}`, { every: (r) => (r && (r.status === 'queued' || r.status === 'running') ? 700 : false) })
export const useRuns = (params: string) => useWs<List<Run>>(`/analyses?${params}`, { every: (d) => (d?.items.some((r) => r.status === 'queued' || r.status === 'running') ? 1500 : false) })

/** A write to the open workspace. Afterwards everything read from the listed places is read again. */
export function useWrite<B = void, R = unknown>(call: (body: B, base: string) => Promise<R>, refresh: string[] = [], done?: (result: R, body: B) => void) {
  const client = useQueryClient()
  const id = useWsId()
  const again = () => Promise.all(refresh.map((key) => client.invalidateQueries({ queryKey: ['ws', id, ...key.split('/').filter(Boolean)] as QueryKey })))
  return useMutation({
    mutationFn: (body: B) => call(body, `/workspaces/${id}`),
    // A conflict means that the page is behind the server, so it is read again.
    onError: (error) => { if (error instanceof ApiError && error.status === 409) void again() },
    onSuccess: async (result, body) => {
      done?.(result, body)
      await again()
    },
  })
}

type Values = Record<string, unknown>
/** An edit form that does not replace the work of somebody else. The server gets the values the form was opened with and refuses when a field
 *  the person changed has got another value meanwhile. After such an answer the person has seen that value, so saving once more replaces it. */
export function useSeen(opened: object) {
  const [seen] = useState<Values>(() => ({ ...opened }))
  return {
    edit: (body: Values, keys = Object.keys(body)) => ({ ...body, was: Object.fromEntries(keys.filter((k) => k in seen).map((k) => [k, seen[k] ?? null])) }),
    saw: (values: object) => { Object.assign(seen, values) },
    failed: (error: unknown) => { if (error instanceof ApiError && error.code === 'changed_elsewhere') Object.assign(seen, error.details.now) },
  }
}

/** Error text in the language of the person; the server message is the fallback. */
export function useErrorText() {
  const t = useTranslations()
  return useCallback(
    (error: unknown) => {
      if (!(error instanceof ApiError)) return t('errors.unknown')
      const fields = (error.details.fields as { field: string; message: string }[] | undefined)?.map((f) => `${f.field}: ${f.message}`).join('; ')
      if (error.code === 'validation_error' && fields) return `${t('errors.validation_error')} ${fields}`
      const now = Object.values((error.details.now ?? {}) as Values)
      // An outline or a style has no short text to show.
      if (error.code === 'changed_elsewhere' && (!now.length || 'shape' in (error.details.now as Values) || now.some((v) => typeof v === 'object' && v !== null))) return t('errors.changed_meanwhile')
      if (error.code === 'changed_elsewhere') return t('errors.changed_elsewhere', { now: now.map((v) => (v === null || v === '' ? t('common.empty') : `«${String(v).slice(0, 120)}»`)).join(', ') })
      return t.has(`errors.${error.code}`) ? t(`errors.${error.code}`) : error.message
    },
    [t],
  )
}
