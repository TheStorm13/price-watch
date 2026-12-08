import { decimalParts, type DecimalString } from './money'

export const MAX_VARIANT_QUANTITY = 2_147_483_647

export function isVariantQuantity(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= MAX_VARIANT_QUANTITY
}

export function formatUnitPrice(price: DecimalString | null | undefined, quantity = 1): string | null {
  if (price == null || quantity <= 1) return null
  const [coefficient, scale] = decimalParts(price)
  const divisor = BigInt(quantity) * 10n ** BigInt(scale)
  const scaled = coefficient * 100n
  const kopecks = scaled / divisor + (scaled % divisor * 2n >= divisor ? 1n : 0n)
  const rubles = (kopecks / 100n).toLocaleString('ru-RU')
  const fraction = kopecks % 100n
  return fraction === 0n
    ? `${rubles} ₽/шт`
    : `${rubles},${fraction.toString().padStart(2, '0')} ₽/шт`
}

/** Compare price / quantity exactly before rounding either displayed price. */
export function compareUnitPrices(firstPrice: DecimalString, firstQuantity: number, secondPrice: DecimalString, secondQuantity: number) {
  const [first, firstScale] = decimalParts(firstPrice)
  const [second, secondScale] = decimalParts(secondPrice)
  const scale = Math.max(firstScale, secondScale)
  const difference = first * BigInt(secondQuantity) * 10n ** BigInt(scale - firstScale)
    - second * BigInt(firstQuantity) * 10n ** BigInt(scale - secondScale)
  return difference < 0n ? -1 : difference > 0n ? 1 : 0
}
