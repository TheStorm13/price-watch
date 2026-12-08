import type { DecimalString } from '../../utils/money'
import { formatUnitPrice } from '../../utils/unitPrice'

export function UnitPrice({ price, quantity }: { price: DecimalString | null; quantity?: number }) {
  const label = formatUnitPrice(price, quantity)
  return label === null ? null : <span className="block text-xs font-normal whitespace-nowrap text-muted-foreground">{label}</span>
}
