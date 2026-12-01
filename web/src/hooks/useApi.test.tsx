import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { SWRConfig } from 'swr'
import type { ReactNode } from 'react'
import * as api from '@/api/client'
import { useAuth } from '@/auth/AuthContext'
import { usePipelineEvents, usePipelineOverview, usePipelineRuns } from './useApi'

vi.mock('@/api/client', () => ({
  fetchPipelineOverview: vi.fn(), fetchPipelineRuns: vi.fn(), fetchPipelineEvents: vi.fn(),
}))
vi.mock('@/auth/AuthContext', () => ({ useAuth: vi.fn() }))

beforeEach(() => {
  vi.useFakeTimers()
  vi.resetAllMocks()
  vi.mocked(useAuth).mockReturnValue({ user: { id: 1, is_admin: true } } as ReturnType<typeof useAuth>)
  vi.mocked(api.fetchPipelineOverview).mockResolvedValue({ jobs: [], budgets: [], cooldown_sources: [] })
  vi.mocked(api.fetchPipelineRuns).mockResolvedValue([])
  vi.mocked(api.fetchPipelineEvents).mockResolvedValue([])
})
afterEach(() => { cleanup(); vi.useRealTimers() })

function wrapper({ children }: { children: ReactNode }) {
  return <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>{children}</SWRConfig>
}

it('refreshes overview, runs and events every 15 seconds while the page stays open', async () => {
  const completed = { id: 7, job_id: 1, started_at: '2026-10-17T00:30:00Z', finished_at: '2026-10-17T00:31:00Z', outcome: 'clean', requests: 2, saved: 1, detail_failures: 0, error: null }
  const event = { id: 8, ts: '2026-10-17T00:31:00Z', source: 'xhs', event: 'saved', job_id: 1, run_id: 7, payload: null }
  const { result, unmount } = renderHook(() => ({ overview: usePipelineOverview().data, runs: usePipelineRuns().data, events: usePipelineEvents(50).data }), { wrapper })
  await act(async () => { await vi.advanceTimersByTimeAsync(0) })
  expect(result.current.runs).toEqual([])
  vi.mocked(api.fetchPipelineRuns).mockResolvedValue([completed])
  vi.mocked(api.fetchPipelineEvents).mockResolvedValue([event])
  await act(async () => { await vi.advanceTimersByTimeAsync(15000) })
  expect(api.fetchPipelineOverview).toHaveBeenCalledTimes(2)
  expect(api.fetchPipelineRuns).toHaveBeenCalledTimes(2)
  expect(api.fetchPipelineEvents).toHaveBeenCalledTimes(2)
  expect(result.current.runs).toEqual([completed])
  expect(result.current.events).toEqual([event])
  unmount()
  await act(async () => { await vi.advanceTimersByTimeAsync(15000) })
  expect(api.fetchPipelineRuns).toHaveBeenCalledTimes(2)
})

it('does not fetch or poll for a non-admin user', async () => {
  vi.mocked(useAuth).mockReturnValue({ user: { id: 2, is_admin: false } } as ReturnType<typeof useAuth>)
  renderHook(() => [usePipelineOverview(), usePipelineRuns(), usePipelineEvents(50)], { wrapper })
  await act(async () => { await vi.advanceTimersByTimeAsync(30000) })
  expect(api.fetchPipelineOverview).not.toHaveBeenCalled()
  expect(api.fetchPipelineRuns).not.toHaveBeenCalled()
  expect(api.fetchPipelineEvents).not.toHaveBeenCalled()
})
