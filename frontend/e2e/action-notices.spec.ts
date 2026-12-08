import { expect, test } from '@playwright/test'

test('shows operation results in a fixed position above settings and gives each five seconds', async ({ page }) => {
  await page.clock.install()
  await page.goto('/cards')

  const settingsButton = page.getByRole('button', { name: 'Настройки', exact: true })
  await settingsButton.click()
  const settings = page.getByRole('dialog', { name: 'Настройки', exact: true })
  const save = settings.getByRole('button', { name: 'Сохранить условия' })
  await expect(save).toBeEnabled()
  await save.scrollIntoViewIfNeeded()
  const originalPosition = await save.boundingBox()

  const region = page.getByRole('region', { name: 'Результаты действий' })
  const read = region.getByRole('button', { name: 'Прочитано' })
  await save.click()
  await expect(region.getByText('Условия покупки сохранены')).toBeVisible()
  await expect(read).not.toBeFocused()
  await expect.poll(() => save.boundingBox()).toEqual(originalPosition)
  await expect.poll(async () => {
    const bounds = await region.getByText('Условия покупки сохранены').locator('../..').boundingBox()
    if (!bounds) return null
    return { top: Math.round(bounds.y), center: Math.round(bounds.x + bounds.width / 2) }
  }).toEqual({ top: 64, center: Math.round(page.viewportSize()!.width / 2) })

  await page.evaluate(async () => {
    const modulePath = '/src/api/mockApi.ts'
    const { mockApi } = await import(/* @vite-ignore */ modulePath)
    mockApi.updatePurchaseSettings = async () => { throw new Error('Сохранение недоступно') }
  })
  await save.click()
  await expect(save).toBeEnabled()
  await expect(region.getByText('Сохранение недоступно')).toBeHidden()
  await read.click()
  await expect(settings).toBeVisible()
  await expect(region.getByText('Условия покупки сохранены')).toBeHidden()
  await expect(region.getByText('Сохранение недоступно')).toBeVisible()
  await expect.poll(() => save.boundingBox()).toEqual(originalPosition)
  // Hovering the button does not pause the five-second timer.
  await read.hover()
  await page.clock.runFor(4000)
  await expect(region.getByText('Сохранение недоступно')).toBeVisible()
  await page.clock.runFor(1100)
  await expect(region.getByText('Сохранение недоступно')).toBeHidden()

  await save.click()
  await expect(read).toBeVisible()
  await save.focus()
  for (let index = 0; index < 8 && !await read.evaluate(node => node === document.activeElement); index++) {
    await page.keyboard.press('Tab')
  }
  await expect(read).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(read).toBeHidden()
  await expect(settings).toBeVisible()
})

test('keeps field validation in the drawer and overlays an operation failure in a narrow window', async ({ page }) => {
  await page.setViewportSize({ width: 480, height: 720 })
  await page.goto('/cards')
  await page.getByRole('button', { name: 'Добавить товар', exact: true }).click()
  const drawer = page.getByRole('dialog', { name: 'Добавить товар' })
  const article = drawer.getByLabel('Артикул', { exact: true })
  const save = drawer.getByRole('button', { name: 'Добавить', exact: true })
  const region = page.getByRole('region', { name: 'Результаты действий' })

  await article.fill('abc')
  await save.click()
  await expect(article).toHaveAttribute('aria-invalid', 'true')
  await expect(drawer.getByRole('alert')).toBeVisible()
  await expect(region.getByRole('button')).toHaveCount(0)

  await page.evaluate(async () => {
    const modulePath = '/src/api/mockApi.ts'
    const { mockApi } = await import(/* @vite-ignore */ modulePath)
    mockApi.createCard = async () => { throw new Error('Не удалось сохранить товар. '.repeat(8).trim()) }
  })
  await article.fill('1234567890')
  await save.click()
  await expect(article).toHaveAttribute('aria-invalid', 'false')
  const notice = region.getByRole('listitem')
  await expect(notice).toContainText('Не удалось сохранить товар')
  await expect.poll(async () => {
    const bounds = await notice.boundingBox()
    if (!bounds) return false
    return Math.round(bounds.y) === 64 && bounds.x >= 16
      && bounds.x + bounds.width <= 464 && Math.round(bounds.x + bounds.width / 2) === 240
  }).toBe(true)
  await notice.getByRole('button', { name: 'Прочитано' }).click()
  await expect(drawer).toBeVisible()
  await expect(article).toHaveValue('1234567890')
})
