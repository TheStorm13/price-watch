import { useActionNotice } from '@/components/ui/action-notices'
import { ApiError } from '../../api/client'
import { useState } from 'react'
import { useCatalog, useUpdateCard } from '../../api/queries'
import type { TrackedCardView } from '../../types/domain'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Field, FieldGroup, FieldLabel, FieldDescription, FieldError } from '@/components/ui/field'

export function TargetPriceForm({ card }: { card: TrackedCardView }) {
  const save = useUpdateCard()
  const catalog = useCatalog()
  const assessment = catalog.data?.cards.find(item => item.id === card.id)?.purchaseAssessment
  const [value, setValue] = useState(card.targetPrice ?? '')
  const [error, setError] = useState<string | null>(null)
  const publishNotice = useActionNotice()
  return <section className="target-price-panel" aria-label="Целевая цена">
    <form onSubmit={async event => {
      event.preventDefault(); setError(null)
      try { await save.mutateAsync({ cardId: card.id, input: { targetPrice: value.trim() ? value.replace(',', '.') : null } }); publishNotice('success', 'Целевая цена сохранена') }
      catch (reason) {
        if (reason instanceof ApiError && reason.field === 'targetPrice') setError(reason.message)
        else publishNotice('error', reason instanceof Error ? reason.message : String(reason))
      }
    }}><FieldGroup>
      <Field data-invalid={!!error}><FieldLabel htmlFor="target-price">Куплю за, ₽</FieldLabel>
        <Input aria-invalid={!!error} disabled={save.isPending} id="target-price" aria-describedby={error ? "target-price-hint target-price-error" : "target-price-hint"} inputMode="decimal" value={value} onChange={e => { setValue(e.target.value); setError(null) }} />
        <FieldDescription id="target-price-hint">Цена для главного варианта. Звезда появится, когда товар в наличии и стоит не больше этой суммы. Очистите поле, чтобы убрать цель.</FieldDescription>
        {error ? <FieldError id="target-price-error">{error}</FieldError> : null}
      </Field>
      {!assessment?.historyEligible ? <FieldDescription>Для условий по диапазону и доле выгоды нужна история больше 14 суток. Целевая цена работает сразу.</FieldDescription> : null}
      <Button variant="outline" type="submit" disabled={save.isPending}>Сохранить целевую цену</Button>
    </FieldGroup></form>
  </section>
}
