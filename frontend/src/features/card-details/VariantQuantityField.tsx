import { useActionNotice } from '@/components/ui/action-notices'
import { ApiError } from '../../api/client'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { InputGroup, InputGroupInput } from '@/components/ui/input-group'
import { isVariantQuantity } from '../../utils/unitPrice'

const saveDelay = 500

interface QuantityDraft {
  value: string
  changedAt: number
}

interface Props {
  id: number
  label: string
  quantity: number
  onSave: (quantity: number) => Promise<unknown>
}

export function VariantQuantityField({ id, label, quantity, onSave }: Props) {
  const publishNotice = useActionNotice()
  const [draft, setDraft] = useState<QuantityDraft | null>(null)
  const [failure, setFailure] = useState<{ draft: QuantityDraft; message?: string } | null>(null)
  const [saving, setSaving] = useState(false)
  const pending = useRef<{ draft: QuantityDraft; result: Promise<number> } | null>(null)
  const fieldId = `quantity-${id}`
  const error = failure && failure.draft === draft ? failure.message : undefined

  const save = useCallback(() => {
    if (!draft || pending.current?.draft === draft) return
    const next = Number(draft.value)
    if (!/^\d+$/.test(draft.value) || !isVariantQuantity(next)) {
      setFailure({ draft, message: 'Введите целое число от 1 до 2 147 483 647.' })
      return
    }
    if (!pending.current && next === quantity) {
      setDraft(null)
      return
    }

    setSaving(true)
    setFailure(null)
    // An edit flushed on blur can outlive the field. Keep writes in input order.
    const previous = pending.current?.result ?? Promise.resolve(quantity)
    const result = previous.then(async (savedQuantity) => {
      try {
        if (next !== savedQuantity) await onSave(next)
        setDraft((current) => current === draft ? null : current)
        return next
      } catch (caught) {
        const message = caught instanceof Error ? caught.message : 'Не удалось сохранить количество'
        if (caught instanceof ApiError && caught.field === 'quantity') {
          setFailure({ draft, message })
        } else {
          setFailure({ draft })
          publishNotice('error', message)
        }
        return savedQuantity
      }
    })
    pending.current = { draft, result }
    void result.then(() => {
      if (pending.current?.result === result) {
        pending.current = null
        setSaving(false)
      }
    })
  }, [draft, onSave, publishNotice, quantity])

  useEffect(() => {
    if (!draft || saving || failure?.draft === draft) return
    const timer = window.setTimeout(save, Math.max(0, draft.changedAt + saveDelay - Date.now()))
    return () => window.clearTimeout(timer)
  }, [draft, failure, save, saving])

  return <FieldGroup className="w-28">
    <Field data-invalid={!!error} aria-busy={saving}>
      <FieldLabel className="sr-only" htmlFor={fieldId}>Количество: {label}</FieldLabel>
      <InputGroup>
        <InputGroupInput
          id={fieldId}
          className={draft === null && quantity === 1 ? 'text-muted-foreground focus:text-foreground' : undefined}
          inputMode="numeric"
          value={draft?.value ?? String(quantity)}
          aria-invalid={!!error}
          aria-describedby={error ? `${fieldId}-error` : undefined}
          onChange={(event) => setDraft({ value: event.target.value, changedAt: Date.now() })}
          onBlur={save}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              save()
            }
          }}
        />
      </InputGroup>
      {error ? <FieldError id={`${fieldId}-error`} className="whitespace-normal">{error}</FieldError> : null}
    </Field>
  </FieldGroup>
}
