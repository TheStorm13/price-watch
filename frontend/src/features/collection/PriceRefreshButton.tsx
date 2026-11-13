import { useState } from 'react'
import { ChevronDown, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import type { RunStartInput } from '../../types/domain'

export function PriceRefreshButton({ collecting, start }: {
  collecting: boolean
  start: (input?: RunStartInput) => void
}) {
  const [open, setOpen] = useState(false)
  const [wasCollecting, setWasCollecting] = useState(collecting)
  if (collecting !== wasCollecting) {
    setWasCollecting(collecting)
    if (collecting) setOpen(false)
  }

  return (
    <div className="flex w-full" role="group" aria-label="Обновление цен">
      <Button className="min-w-0 flex-1 justify-start rounded-r-none" disabled={collecting} onClick={() => start()}>
        <RefreshCw data-icon="inline-start" aria-hidden="true" />Обновить цены
      </Button>
      <DropdownMenu open={open && !collecting} onOpenChange={setOpen}>
        <DropdownMenuTrigger asChild>
          <Button className="w-10 rounded-l-none border-l-primary-foreground/25 px-0" disabled={collecting} aria-label="Варианты обновления цен">
            <ChevronDown aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-72 max-w-[calc(100vw-2rem)]">
          <DropdownMenuItem className="items-start gap-2 p-2" disabled={collecting} onSelect={() => start({ discoverAll: true })}>
            <RefreshCw className="mt-0.5" aria-hidden="true" />
            <span className="flex flex-col gap-1">
              <span>Обновить все цены</span>
              <span className="text-xs text-muted-foreground">Отслеживаемые и неотслеживаемые товары</span>
            </span>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
