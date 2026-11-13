import { marketplaceLabel } from '../../utils/format'
import { cn } from '@/lib/utils'
import { Card, CardHeader, CardTitle, CardContent, CardFooter } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { AlertCircle, Check, LoaderCircle, Square, X } from 'lucide-react'
import { Button } from '../../components/ui/button'
import { HelpHint } from '@/components/product/HelpHint'
import { useRun } from '../../api/queries'
import { useCollection } from './CollectionProvider'

export function ActiveCollectionPanel() {
  const { run, continueRun, isContinuing, continueError, dismiss, retryErrors, isRetrying, retryError, stopRun, isStopping, stopError } = useCollection()
  const hasErrors = run?.status === 'completed_with_errors' || run?.status === 'failed'
  const details = useRun(hasErrors ? run.id : null, true)
  if (!run) return null

  const stopping = isStopping || run.status === 'stopping'
  const cancelled = run.status === 'cancelled'
  const waiting = run.status === 'waiting_for_user' && !stopping
  const complete = ['completed', 'completed_with_errors', 'failed', 'cancelled'].includes(run.status)
  const progress = run.totalCount ? Math.round(((run.successCount + run.failureCount) / run.totalCount) * 100) : null
  const title = cancelled ? 'Обновление остановлено' : stopping ? 'Останавливаем обновление…' : complete
    ? run.status === 'completed' ? 'Цены обновлены' : 'Обновление завершено с ошибками'
    : 'Обновление цен'

  return (
    <Card asChild className="gap-3 p-4 has-data-[slot=card-footer]:pb-4"><aside className="collection-panel" aria-live="polite" aria-label="Состояние обновления цен">
      <CardHeader className="flex shrink-0 flex-row items-center gap-2 p-0">
        <span className={cn('collection-panel__symbol', hasErrors ? 'is-error' : waiting ? 'is-warning' : !cancelled && complete && 'is-complete')}>
          {waiting || hasErrors ? <AlertCircle /> : cancelled ? <Square /> : complete ? <Check /> : <LoaderCircle className="spin" />}
        </span>
        <CardTitle className="min-w-0 flex-1">{title}</CardTitle>
        {complete ? <Button variant="ghost" size="icon-sm" className="ml-auto" onClick={dismiss} aria-label="Закрыть"><X /></Button> : null}
      </CardHeader>
      <CardContent className="min-h-0 overflow-y-auto px-0">{waiting ? (
        <div className="collection-panel__challenge">
          <div>
            <strong>Требуется проверка в Chrome</strong>
            <p>{run.challenge?.message ?? 'Завершите проверку в открывшемся Chrome, затем продолжите'}</p>
          </div>
          <div className="collection-panel__challenge-actions">
            <Button variant="default" onClick={continueRun} disabled={isContinuing}>{isContinuing ? 'Продолжаем…' : 'Проверка пройдена'}</Button>
          </div>
          {continueError ? <Alert variant="destructive"><AlertDescription>{continueError}</AlertDescription></Alert> : null}
        </div>
      ) : complete ? (
        <div className="collection-panel__result">
          <p>Успешно: {run.successCount} · Ошибок: {run.failureCount}</p>
          {hasErrors ? <>
            {details.data?.diagnosticsStatus === 'limited' ? <p>Показаны примеры ошибок <HelpHint label="Примеры ошибок">Технические подробности сокращены.</HelpHint></p> : null}
            {details.data?.diagnosticsStatus === 'expired' ? <p>Подробности прошлого запуска удалены <HelpHint label="Срок хранения диагностики">Диагностика хранится только для последнего запуска.</HelpHint></p> : null}
            {details.isLoading ? <p>Загружаем подробности ошибок…</p> : details.isError ? <Button variant="ghost" onClick={() => void details.refetch()}>Не удалось загрузить ошибки. Повторить</Button> : details.data?.errors?.length ? (
              <details className="collection-panel__errors">
                <summary>Показать ошибки</summary>
                <ul>{details.data.errors.map((error, index) => <li key={`${error.cardId}-${index}`}>
                  <strong>{error.externalId ? `${error.marketplace?.toUpperCase()} · ID ${error.externalId}` : 'Ошибка сбора'}</strong>
                  <span>{error.message}</span>
                  {error.traceback ? <details><summary>Технические подробности</summary><pre>{error.traceback}</pre></details> : null}
                </li>)}</ul>
              </details>
            ) : details.data?.diagnosticsStatus === 'expired' ? null : <p>Подробностей об ошибках нет.</p>}
          </> : null}
          {hasErrors || cancelled ? <>
            {run.retryScopeIncomplete ? <p>Повторятся только известные варианты.</p> : null}
            {run.retryableCount > 0 ? <Button variant="outline" onClick={retryErrors} disabled={isRetrying}>{isRetrying ? 'Повторяем…' : 'Повторить неудавшиеся и оставшиеся'}</Button> : null}
            {retryError ? <Alert variant="destructive"><AlertDescription>{retryError}</AlertDescription></Alert> : null}
          </> : null}
        </div>
      ) : (
        <p className="collection-panel__current">
          {stopping ? 'Завершаем запросы и закрываем ресурсы сбора…' : run.current ? `Обработка товаров ${marketplaceLabel[run.current.marketplace]}` : 'Обработка товаров'}
        </p>
      )}
        {!complete && stopError ? <Alert variant="destructive"><AlertDescription>{stopError}</AlertDescription></Alert> : null}
      </CardContent><CardFooter className="flex shrink-0 flex-wrap gap-3 border-t-0 bg-transparent px-0 pt-3 pb-0"><div className="collection-panel__progress-row min-w-0 flex-1">
        <Progress value={progress} aria-label="Прогресс обновления цен" className="flex-1" />
        <span className="shrink-0 whitespace-nowrap">{run.totalCount ? `${run.successCount + run.failureCount} из ${run.totalCount}` : 'Подготовка…'}</span>
      </div>
      {!complete ? <Button variant="outline" size="sm" onClick={stopRun} disabled={stopping}>
        {stopping ? <LoaderCircle data-icon="inline-start" className="spin" /> : <Square data-icon="inline-start" />}
        {stopping ? 'Останавливаем…' : 'Остановить'}
      </Button> : null}
    </CardFooter></aside></Card>
  )
}
