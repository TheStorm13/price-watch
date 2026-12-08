import { ActionNoticeProvider } from "@/components/ui/action-notices"
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { CollectionProvider } from '../features/collection/CollectionProvider'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>
      <ActionNoticeProvider><CollectionProvider>{children}</CollectionProvider></ActionNoticeProvider>
    </QueryClientProvider>
  )
}
