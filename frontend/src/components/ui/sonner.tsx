import { Toaster as Sonner } from 'sonner'

export function Toaster() {
  return <Sonner position="top-center" offset={{ top: 64 }} mobileOffset={{ top: 64 }}
    visibleToasts={1} hotkey={[]} customAriaLabel="Результаты действий" />
}
