import type { TrackedCardView } from '../../types/domain'

export function catalogPrice(card: TrackedCardView | null | undefined) {
  return card?.displayVariant?.currentPrice ?? card?.currentPrice ?? null
}

export function catalogAvailability(card: TrackedCardView | null | undefined) {
  return (card?.displayVariant ?? card)?.currentAvailability ?? null
}
