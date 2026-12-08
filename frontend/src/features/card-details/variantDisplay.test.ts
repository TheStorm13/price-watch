import { expect, it } from 'vitest'
import type { TrackedVariant } from '../../types/domain'
import { formatUnitPrice } from '../../utils/unitPrice'
import { lowestUnitPriceVariant } from './variantDisplay'

function variant(id: number, currentPrice: string | null, quantity: number, isTracked = true): TrackedVariant {
  return {
    id, cardId: 1, currentPrice, quantity, isTracked, trackingEnabled: isTracked, externalId: String(id),
    title: '', options: {}, url: null, currentAvailability: 'in_stock', lastObservedAt: null, updatedAt: null,
  }
}

it('compares exact unit prices, including single units and zero, and skips disabled or unpriced variants', () => {
  const variants = [
    variant(1, '1.00', 1, false),
    variant(2, '3.00', 3),
    variant(3, '3.99', 4),
    variant(4, '0', 10, false),
    variant(5, null, 100),
  ]
  expect(formatUnitPrice('3.99', 4)).toBe(formatUnitPrice('3', 3))
  expect(lowestUnitPriceVariant(variants, 1)?.id).toBe(3)
  expect(lowestUnitPriceVariant(variants.filter(({ id }) => id !== 3), 1)?.id).toBe(1)
  expect(lowestUnitPriceVariant([...variants, variant(6, '0.00', 1)], 1)?.id).toBe(6)
  expect(lowestUnitPriceVariant(variants.slice(3), 1)).toBeUndefined()
})

it('uses the lowest ID among equally priced tracked variants when the primary is more expensive', () => {
  expect(lowestUnitPriceVariant([variant(3, '15', 10), variant(2, '3', 2), variant(1, '2', 1)], 1)?.id).toBe(2)
})

it('formats a price per unit only for priced multipacks', () => {
  expect(formatUnitPrice(null, 2)).toBeNull()
  expect(formatUnitPrice('10', 1)).toBeNull()
  expect(formatUnitPrice('105', 2)).toBe('52,50 ₽/шт')
  expect(formatUnitPrice('0.01', 2)).toBe('0,01 ₽/шт')
  expect(formatUnitPrice('0', 2)).toBe('0 ₽/шт')
})
