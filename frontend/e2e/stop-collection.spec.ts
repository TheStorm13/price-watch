import { expect, test } from '@playwright/test'

for (const state of ['queued', 'running', 'waiting'] as const) {
  test(`stop ${state} collection from progress panel`, async ({ page }) => {
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
    await page.setViewportSize({ width: state === 'waiting' ? 390 : 1280, height: 900 })
    await page.goto('/cards')
    await expect(page).toHaveTitle('Price watch')
    await expect(page.getByRole('main')).not.toBeEmpty()
    const sidebar = page.getByRole('complementary', { name: 'Боковая панель' })
    await sidebar.getByRole('button', { name: 'Обновить цены', exact: true }).click()
    const panel = page.getByRole('complementary', { name: 'Состояние обновления цен' })
    await expect(panel.getByRole('button', { name: 'Остановить', exact: true })).toBeEnabled()
    if (state === 'running') await page.waitForTimeout(1800) // Demo moves queued -> running after 900 ms, polled each second.
    if (state === 'waiting') await expect(panel.getByRole('button', { name: 'Проверка пройдена' })).toBeVisible({ timeout: 10000 })
    const count = await panel.locator('.collection-panel__progress-row span').innerText()
    await panel.getByRole('button', { name: 'Остановить', exact: true }).click()
    if (state !== 'queued') {
      await expect(panel.getByRole('button', { name: 'Останавливаем…' })).toBeDisabled()
      await expect(sidebar.getByRole('button', { name: 'Обновить цены', exact: true })).toBeDisabled()
      await expect(panel.getByRole('button', { name: 'Проверка пройдена' })).not.toBeVisible()
      await page.screenshot({ path: `/tmp/price-watch-stopping-${state}.png` })
    }
    await expect(panel).toContainText('Обновление остановлено')
    await expect(panel).toContainText(count)
    await expect(panel.getByRole('button', { name: 'Повторить неудавшиеся и оставшиеся' })).toBeEnabled()
    await expect(sidebar.getByRole('button', { name: 'Обновить цены', exact: true })).toBeEnabled()
    const box = await panel.boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width)
    await page.screenshot({ path: `/tmp/price-watch-stopped-${state}.png` })
    await panel.getByRole('button', { name: 'Закрыть' }).click()
    await expect(panel).not.toBeVisible()
    expect(errors).toEqual([])
  })
}
