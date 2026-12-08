import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { api } from '../../api/client'
import { CollectionProvider, useCollectionActions } from './CollectionProvider'

const publishNotice = vi.hoisted(() => vi.fn())
vi.mock('@/components/ui/action-notices', () => ({ useActionNotice: () => publishNotice }))


vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('../../api/client', () => ({ isDesktopMode: true, api: {
  getRun: vi.fn(), listRuns: vi.fn().mockResolvedValue([]), startRun: vi.fn(),
} }))
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.clear() })
it('prepares desktop collection before forwarding full scope and reports preparation errors', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  let prepared!: () => void
  vi.mocked(invoke).mockImplementationOnce(() => new Promise<void>(resolve => { prepared = resolve }))
    .mockRejectedValueOnce(new Error('Chrome занят'))
  vi.mocked(api.startRun).mockRejectedValueOnce(new Error('API недоступен'))
  function Controls() {
    const state = useCollectionActions()
    return <><button disabled={state.collecting} onClick={() => state.start({ discoverAll: true })}>Full</button></>
  }
  render(<QueryClientProvider client={client}><CollectionProvider><Controls /></CollectionProvider></QueryClientProvider>)
  fireEvent.click(screen.getByRole('button'))
  await waitFor(() => expect(screen.getByRole('button')).toBeDisabled())
  expect(invoke).toHaveBeenCalledWith('prepare_collection')
  expect(api.startRun).not.toHaveBeenCalled()
  await act(async () => prepared())
  await waitFor(() => expect(publishNotice).toHaveBeenLastCalledWith('error', 'API недоступен'))
  expect(api.startRun).toHaveBeenCalledExactlyOnceWith({ discoverAll: true })
  fireEvent.click(screen.getByRole('button'))
  await waitFor(() => expect(publishNotice).toHaveBeenLastCalledWith('error', 'Chrome занят'))
  expect(api.startRun).toHaveBeenCalledTimes(1)
  cleanup(); client.clear()
})
