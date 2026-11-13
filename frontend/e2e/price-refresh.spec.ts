import { expect, test } from '@playwright/test'

for (const full of [false, true]) {
  test(`split refresh: ${full ? 'all' : 'tracked'} variants ignore catalog search`, async ({ page }) => {
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
    const width = full ? 1024 : 1440
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/cards')
    await expect(page).toHaveTitle('Price watch')
    await expect(page.getByRole('main')).not.toBeEmpty()
    const now = new Date().toISOString()
    const document = { version: 3, cards: [{ marketplace: 'ozon', externalId: '987654321', title: 'Полный сбор',
      url: 'https://www.ozon.ru/product/987654321/', createdAt: now, dealsEnabled: true, primaryExternalId: '987654321',
      variants: ['987654321', '987654322'].map(externalId => ({ externalId, title: 'Вариант',
        trackingEnabled: false, url: `https://www.ozon.ru/product/${externalId}/`,
        history: [{ price: '100', availability: 'in_stock', observedAt: now }],
      })),
    }] }
    await page.getByRole('button', { name: 'Настройки', exact: true }).click()
    await page.getByRole('dialog', { name: 'Настройки', exact: true }).getByRole('button', { name: 'Импорт', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Импорт товаров' })
    await dialog.locator('input[type="file"]').setInputFiles({ name: 'prices.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(document)) })
    await expect(dialog).toContainText('Добавлено: 1')
    await dialog.getByRole('button', { name: 'Импортировать' }).click()
    await expect(dialog).not.toBeVisible()
    await page.getByRole('textbox', { name: 'Поиск по названию или артикулу', exact: true }).fill('Полный сбор')
    const sidebar = page.getByRole('complementary', { name: 'Боковая панель' })
    const trigger = sidebar.getByRole('button', { name: 'Варианты обновления цен' })
    await trigger.focus()
    await page.keyboard.press('ArrowDown')
    const menu = page.getByRole('menu')
    await expect(menu).toContainText('Отслеживаемые и неотслеживаемые товары')
    const box = await menu.boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(width)
    await page.screenshot({ path: `/tmp/price-watch-refresh-${full ? 'full' : 'ordinary'}.png` })
    await page.keyboard.press('Escape')
    await expect(trigger).toBeFocused()
    await expect(page.getByRole('complementary', { name: 'Состояние обновления цен' })).not.toBeVisible()
    if (full) {
      await trigger.click()
      await page.getByRole('menuitem', { name: /Обновить все цены/ }).click()
    } else {
      await sidebar.getByRole('button', { name: 'Обновить цены', exact: true }).click()
    }
    const panel = page.getByRole('complementary', { name: 'Состояние обновления цен' })
    await expect(panel).toContainText(`0 из ${full ? 7 : 6}`)
    await expect(menu).not.toBeVisible()
    await expect(trigger).toBeDisabled()
    await expect(sidebar.getByRole('button', { name: 'Обновить цены', exact: true })).toBeDisabled()
    expect(errors).toEqual([])
  })
}
