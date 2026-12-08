import type { TrackedVariant } from '../../types/domain'
import { compareUnitPrices } from '../../utils/unitPrice'

export function variantLabel(variant: TrackedVariant) {
  return Object.entries(variant.options).map(([key, value]) => `${key}: ${value}`).join(' · ') || variant.title || 'Без названия'
}

const variantNames = new Intl.Collator('ru', { numeric: true, sensitivity: 'base' })

export function sortVariants(variants: TrackedVariant[]) {
  return variants.toSorted((a, b) => variantNames.compare(variantLabel(a), variantLabel(b)))
}

export function lowestUnitPriceVariant(variants: TrackedVariant[], primaryId: number | null | undefined) {
  let lowest: (TrackedVariant & { currentPrice: string }) | undefined
  for (const variant of variants) {
    const { currentPrice } = variant
    if ((!variant.isTracked && variant.id !== primaryId) || currentPrice === null) continue
    if (!lowest) {
      lowest = { ...variant, currentPrice }
      continue
    }
    const comparison = compareUnitPrices(currentPrice, variant.quantity, lowest.currentPrice, lowest.quantity)
    if (comparison < 0 || (comparison === 0 && (
      variant.id === primaryId || (lowest.id !== primaryId && variant.id < lowest.id)
    ))) {
      lowest = { ...variant, currentPrice }
    }
  }
  return lowest
}

/** Identity-based colors stay stable when variants are filtered or reordered. */
export function variantColor(externalId: string) {
  let hash = 0
  for (const char of externalId) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return `hsl(${(hash * 137.508) % 360} 65% 43%)`
}
