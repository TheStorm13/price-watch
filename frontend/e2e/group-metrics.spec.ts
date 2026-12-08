import { selectMany } from './catalog-controls'
import { expect, test, type Page } from '@playwright/test'

async function choose(page: Page, name: string, value: string) {
  await page.getByRole('combobox', { name, exact: true }).click()
  await page.getByRole('option', { name: value, exact: true }).click()
  await expect(page.getByRole('combobox', { name, exact: true })).toHaveText(value)
  await expect(page.getByRole('combobox', { name, exact: true })).toHaveAttribute('aria-expanded', 'false')
}
/** Equal one-day intervals keep time-weighted fixture metrics stable as dates advance. */
function fixtureCard(externalId: string, marketplace: string, prices: number[], tag: string, quantity = 1, trackingEnabled = false) {
  return { externalId, marketplace, title: `Fixture товар ${externalId}`, url: null, imageUrl: null,
    tags: [tag], createdAt: '2026-10-01T12:00:00Z', dealsEnabled: true,
    primaryExternalId: marketplace==='wildberries'?`${externalId}:1`:externalId,
    variants:[{quantity,trackingEnabled,externalId:marketplace==='wildberries'?`${externalId}:1`:externalId,url:null,history: prices.map((price, index) => ({ price: String(price), availability: 'in_stock', observedAt: new Date(Date.now() - (prices.length - index) * 86400000).toISOString() })) }] }
}
async function importFixture(page: Page, document: object) {
  await page.getByRole('button', { name: 'Настройки', exact: true }).click()
  await page.getByRole('dialog', { name: 'Настройки', exact: true }).getByRole('button', { name: 'Импорт', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Импорт товаров' })
  await dialog.locator('input[type="file"]').setInputFiles({ name: 'fixture.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(document)) })
  await expect(dialog.getByRole('button', { name: 'Импортировать', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: 'Импортировать', exact: true }).click()
  await expect(dialog).toHaveCount(0)
}
const members = [{ marketplace: 'ozon', externalId: '901' }, { marketplace: 'wildberries', externalId: '902' }]

test('выгода и максимум видны после отключения участия, фильтр исключает товар', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/cards')
  await expect(page).toHaveTitle('Price watch')
  await importFixture(page, { version: 3, groups: [], cards: [fixtureCard('901', 'ozon', [100, 60, 70], 'savings'),
    fixtureCard('903', 'ozon', [100, 110], 'zero'), fixtureCard('904', 'ozon', [100], 'no-baseline')] })
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture')
  await expect(page.locator('.cards-table__product').filter({ hasText: 'Fixture товар 903' }).locator('.catalog-savings__maximum')).toHaveText('5 ₽')
  await expect(page.locator('.cards-table__product').filter({ hasText: 'Fixture товар 904' }).locator('.catalog-savings__maximum')).toHaveText('0 ₽')
  const row = page.locator('.cards-table__product').filter({ hasText: 'Fixture товар 901' })
  await expect(row.locator('.deal-savings')).toHaveText('7 ₽')
  await expect(row.locator('.catalog-savings__maximum')).toHaveText('17 ₽')
  const sizes = await row.locator('.catalog-savings > span').evaluateAll(elements => elements.map(element => ({
    font: parseFloat(getComputedStyle(element).fontSize), top: element.getBoundingClientRect().top,
  })))
  expect(sizes[1].font).toBeLessThan(sizes[0].font)
  expect(sizes[1].top).toBeGreaterThan(sizes[0].top)
  const heading = page.getByRole('columnheader', { name: /Выгода \/ макс\./ })
  await expect(heading.getByRole('button', { name: 'Выгода / макс.', exact: true })).toHaveCount(1)
  await row.getByRole('button', { name: /Действия с карточкой/ }).click()
  await page.getByRole('menuitem', { name: 'Исключить из выгодных' }).click()
  await expect(row).toContainText('Исключён из выгодных')
  await expect(row.locator('.deal-savings')).toHaveText('7 ₽')
  await expect(row.locator('.catalog-savings__maximum')).toHaveText('17 ₽')
  await choose(page, 'Участие в выгодных', 'Выгодные')
  await expect(row).toHaveCount(0)
  await choose(page, 'Участие в выгодных', 'Все товары')
  await expect(row.locator('.deal-savings')).toHaveText('7 ₽')
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
  expect(errors).toEqual([])
})

test('границы папки, теги и одинаковые интервалы сохраняются при раскрытии и смене вида', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.setViewportSize({ width: 1536, height: 1000 })
  await page.goto('/cards')
  const representative = {
    ...fixtureCard('901', 'ozon', [100, 70], 'Очень длинный тег представителя группы', 4),
    showLowestUnitPrice: true,
  }
  representative.variants.push(fixtureCard('1901', 'ozon', [90], 'tracked', 8, true).variants[0])
  representative.tags.push('Ещё один длинный тег для проверки ширины')
  const name = 'Fixture группа с длинным названием для проверки переноса текста'
  await importFixture(page, { version: 3, cards: [representative,
    fixtureCard('902', 'wildberries', [200, 110], 'other'),
    fixtureCard('903', 'ozon', [60, 80], 'standalone'),
    fixtureCard('904', 'ozon', [60, 90], 'standalone')],
    groups: [{ name, cards: members }, { name: 'Fixture пустая группа', cards: [] }] })
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture')
  await choose(page, 'Сортировка', 'Сначала дешёвые')
  const group = page.locator('.cards-table__group').filter({ hasText: name })
  const toggle = group.locator('.product-group__toggle')
  await expect(group).toContainText('Группа · 2 из 2 товаров')
  await expect(group.locator('td').nth(3)).toContainText('90 ₽')
  await expect(group.locator('td').nth(3)).toContainText('11,25 ₽/шт')
  await expect(group.locator('time')).toHaveCount(0)
  await expect(group.locator('.tag')).toHaveText(representative.tags)
  const empty = page.locator('.cards-table__group').filter({ hasText: 'Fixture пустая группа' })
  await expect(empty).toHaveCount(0)
  for (const width of [1536, 1024]) {
    await page.setViewportSize({ width, height: 1000 })
    await expect(group.locator('td').first()).toHaveCSS('border-top-width', '8px')
    const lastMember = page.locator('.cards-table__nested').last()
    await expect(lastMember).toHaveAttribute('data-block-end', 'true')
    await expect(lastMember.locator('td').first()).toHaveCSS('border-bottom-left-radius', '10px')
    await expect(lastMember.locator('td').first()).toHaveCSS('border-bottom-color', 'rgb(228, 231, 236)')
    for (const row of await page.locator('.cards-table__product:not(.cards-table__nested)').all()) {
      await expect(row.locator('td').first()).toHaveCSS('border-top-width', '8px')
      await expect(row.locator('td').first()).toHaveCSS('border-bottom-left-radius', '10px')
    }
    const tagsFit = await group.locator('.tag-list').evaluate(element => {
      const bounds = element.getBoundingClientRect()
      return [...element.children].every(tag => tag.getBoundingClientRect().right <= bounds.right + 1)
    })
    expect(tagsFit).toBe(true)
    await toggle.focus()
    await page.keyboard.press('Enter')
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(group).toHaveAttribute('data-block-end', 'true')
    await expect(group.getByText('11,25 ₽/шт', { exact: true })).toBeVisible()
    await expect(page.locator('.cards-table__nested')).toHaveCount(0)
    await expect(group.locator('td').first()).toHaveCSS('border-bottom-left-radius', '10px')
    await page.keyboard.press('Enter')
    await expect(page.locator('.cards-table__nested')).toHaveCount(2)
  }
  await page.getByRole('radio', { name: 'Сетка', exact: true }).click()
  const gridGroup = page.locator('.cards-grid__group').filter({ hasText: name })
  await expect(gridGroup.locator('time')).toHaveCount(0)
  await expect(gridGroup.locator('.tag')).toHaveText(representative.tags)
  await expect(gridGroup.getByText('11,25 ₽/шт', { exact: true })).toBeVisible()
  const tile = page.locator('.cards-grid__item').filter({ hasText: 'Fixture товар 901' })
  await expect(tile.getByText('11,25 ₽/шт', { exact: true })).toBeVisible()
  const nested = page.locator('.virtual-grid-row[data-group-member][data-block-end]')
  await expect(nested.locator('.cards-grid')).toHaveCSS('border-bottom-left-radius', '10px')
  await expect(nested).toHaveCSS('padding-bottom', '8px')
  await gridGroup.locator('.product-group__toggle').click()
  await expect(page.locator('.cards-grid--nested')).toHaveCount(0)
  await expect(gridGroup.locator('.product-group__header')).toHaveCSS('border-bottom-left-radius', '10px')
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  expect(errors).toEqual([])
})

test('группа фильтруется по участникам и чередуется с карточками в обоих видах', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()) })
  await page.setViewportSize({ width: 1536, height: 1000 })
  await page.goto('/cards')
  await expect(page).toHaveTitle('Price watch')
  await expect(page.getByRole('heading', { name: 'Товары', exact: true })).toBeVisible()
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
  await importFixture(page, { version: 3, cards: [fixtureCard('901', 'ozon', [60, 70], 'cheap'),
    fixtureCard('902', 'wildberries', [40, 110], 'other'), fixtureCard('903', 'ozon', [60, 80], 'standalone'),
    fixtureCard('904', 'wildberries', [60, 90], 'second')], groups: [
    { name: 'Fixture A', tags: ['own'], cards: members },
    { name: 'Fixture B', cards: [{ marketplace: 'wildberries', externalId: '904' }] },
  ] })
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture')
  await choose(page, 'Сортировка', 'Сначала дешёвые')
  const topRows = page.locator('.cards-table__group, .cards-table__product:not(.cards-table__nested)')
  await expect(topRows).toHaveCount(3)
  await expect(topRows.nth(0)).toContainText('Fixture A')
  await expect(topRows.nth(1)).toContainText('Fixture товар 903')
  await expect(topRows.nth(2)).toContainText('Fixture B')
  const a = page.locator('.cards-table__group').filter({ hasText: 'Fixture A' })
  await expect(a.locator('td').nth(4)).toHaveText('60 ₽') // not the other member's historical 40
  await expect(a.locator('td').nth(5)).toHaveText('65 ₽')
  await selectMany(page, 'Маркетплейсы', ['Wildberries'])
  await expect(page.locator('.cards-table__group')).toHaveCount(2)
  await expect(a).toContainText('1 из 2 товаров')
  await expect(a.locator('td').nth(3)).toHaveText('110 ₽')
  await selectMany(page, 'Маркетплейсы', null)
  await page.getByRole('button', { name: 'Теги', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: 'other', exact: true })).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'own', exact: true })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture товар 902')
  await expect(a).toContainText('1 из 2 товаров')
  await expect(page.locator('.cards-table__nested')).toHaveCount(1)
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture')
  await selectMany(page, 'Теги', ['cheap'])
  await expect(page.locator('.cards-table__group')).toHaveCount(1)
  await expect(page.locator('.cards-table__nested')).toHaveCount(1)
  await selectMany(page, 'Теги', null)
  await page.getByRole('radio', { name: 'Сетка' }).click()
  const grid = page.getByRole('list', { name: 'Отслеживаемые карточки маркетплейсов' })
  await expect(grid.locator(':scope > .cards-grid__group, :scope > .virtual-grid-row:not([data-group-member]) .cards-grid__item')).toHaveCount(3)
  await expect(grid.locator(':scope > .cards-grid__group, :scope > .virtual-grid-row:not([data-group-member]) .cards-grid__item').nth(0)).toContainText('Fixture A')
  await expect(grid.locator(':scope > .cards-grid__group, :scope > .virtual-grid-row:not([data-group-member]) .cards-grid__item').nth(1)).toContainText('Fixture товар 903')
  await expect(grid.locator(':scope > .cards-grid__group, :scope > .virtual-grid-row:not([data-group-member]) .cards-grid__item').nth(2)).toContainText('Fixture B')
  await choose(page, 'Сортировка', 'Сначала дорогие')
  await expect(grid.locator(':scope > .cards-grid__group, :scope > .virtual-grid-row:not([data-group-member]) .cards-grid__item').nth(0)).toContainText('Fixture A')
  await expect(grid.locator(':scope > .cards-grid__group, :scope > .virtual-grid-row:not([data-group-member]) .cards-grid__item').nth(2)).toContainText('Fixture товар 903')
  for (const width of [1024, 1536]) {
    await page.setViewportSize({ width, height: 1000 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
  expect(errors).toEqual([])
})

test('фильтр выгодности меняет участника и представитель зависит от сортировки', async ({ page }) => {
  await page.goto('/cards')
  await expect(page).toHaveTitle('Price watch')
  await expect(page.getByRole('heading', { name: 'Товары', exact: true })).toBeVisible()
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
  await importFixture(page, { version: 3,
    cards: [fixtureCard('901', 'ozon', [60, 70], 'cheap'), fixtureCard('902', 'wildberries', [200, 110], 'other'),
      fixtureCard('903', 'ozon', [10, 20], 'standalone')], groups: [{ name: 'Fixture A', cards: members }] })
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture')
  await choose(page, 'Сортировка', 'Сначала дешёвые')
  const rows = page.locator('.cards-table__group, .cards-table__product:not(.cards-table__nested)')
  await expect(rows.nth(0)).toContainText('Fixture товар 903')
  await expect(rows.nth(1)).toContainText('Fixture A')
  await expect(rows.nth(1)).toContainText('Есть выгодный товар')
  await expect(rows.nth(1).locator('td').nth(2).locator('.catalog-savings > span').first()).toHaveText('Нет выгоды')
  await choose(page, 'Участие в выгодных', 'Выгодные')
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText('1 из 2 товаров')
  await expect(rows.first().locator('td').nth(3)).toHaveText('110 ₽')
  await choose(page, 'Участие в выгодных', 'Невыгодные')
  await expect(rows).toHaveCount(2)
  await expect(rows.nth(1)).toContainText('1 из 2 товаров')

})

test('изменение участия и удаление представителя сразу обновляют поля группы', async ({ page }) => {
  await page.goto('/cards')
  await expect(page).toHaveTitle('Price watch')
  await expect(page.getByRole('heading', { name: 'Товары', exact: true })).toBeVisible()
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
  await importFixture(page, { version: 3,
    cards: [fixtureCard('901', 'ozon', [100, 70], 'cheap'), fixtureCard('902', 'wildberries', [200, 110], 'other')],
    groups: [{ name: 'Fixture A', cards: members }] })
  await page.getByLabel('Поиск по названию или артикулу').fill('Fixture')
  await choose(page, 'Сортировка', 'Сначала дешёвые')
  const group = page.locator('.cards-table__group')
  await expect(group.locator('td').nth(2).locator('.deal-savings')).toHaveText('15 ₽')
  const representative = page.locator('.cards-table__nested').filter({ hasText: 'Fixture товар 901' })
  await representative.getByRole('button', { name: /Действия с карточкой/ }).click()
  await page.getByRole('menuitem', { name: 'Исключить из выгодных' }).click()
  await expect(group.locator('td').nth(2).locator('.deal-savings')).toHaveText('45 ₽')
  await expect(group.locator('td').nth(6)).toContainText('Wildberries')
  await expect(page.locator('.cards-table__nested').last()).toContainText('Fixture товар 901')
  await page.getByRole('checkbox', { name: 'Сначала товары, участвующие в выгодных предложениях', exact: true }).uncheck()
  await expect(group).toContainText('Исключён из выгодных')
  await expect(group).toContainText('Есть выгодный товар')
  await expect(group.locator('td').nth(2).locator('.deal-savings')).toHaveText('15 ₽')
  await representative.getByRole('button', { name: /Действия с карточкой/ }).click()
  await page.getByRole('menuitem', { name: 'Удалить карточку' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Удалить', exact: true }).click()
  await expect(group.locator('td').nth(3)).toHaveText('110 ₽')
  await expect(group.locator('td').nth(5)).toHaveText('155 ₽')
  await expect(group.locator('td').nth(2).locator('.deal-savings')).toHaveText('45 ₽')
  await expect(group.locator('td').nth(6)).toContainText('Wildberries')
  await expect(group).not.toContainText('Исключён из выгодных')
})

test('десятичные цены сортируются точно и отображаются в целых рублях', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()) })
  await page.goto('/cards')
  await expect(page.getByRole('heading', { name: 'Товары', exact: true })).toBeVisible()
  const createdAt = new Date().toISOString()
  await importFixture(page, { version: 3, groups: [], cards: [
    { marketplace: 'ozon', externalId: '9901', title: 'Decimal A', url: null, dealsEnabled: true, createdAt,
      primaryExternalId:'9901',variants:[{externalId:'9901',url:null,history: [{ price: '9.90', availability: 'in_stock', observedAt: createdAt }]}] },
    { marketplace: 'wildberries', externalId: '9902', title: 'Decimal B', url: null, dealsEnabled: true, createdAt,
      primaryExternalId:'9902:1',variants:[{externalId:'9902:1',url:null,history: [{ price: '10.00', availability: 'in_stock', observedAt: createdAt }]}] },
  ] })
  await page.getByLabel('Поиск по названию или артикулу').fill('Decimal')
  await choose(page, 'Сортировка', 'Сначала дешёвые')
  const rows = page.locator('.cards-table__product:not(.cards-table__nested)')
  await expect(rows).toHaveCount(2)
  await expect(rows.nth(0)).toContainText('Decimal A')
  await expect(rows.nth(0)).toContainText('10 ₽')
  await expect(rows.nth(1)).toContainText('Decimal B')
  await expect(rows.nth(1)).toContainText('10 ₽')
  await choose(page, 'Сортировка', 'Сначала дорогие')
  await expect(rows.nth(0)).toContainText('Decimal B')
  await choose(page, 'Сортировка', 'Сначала дешёвые')
  await page.getByRole('radio', { name: 'Сетка' }).click()
  const tiles = page.getByRole('list', { name: 'Отслеживаемые карточки маркетплейсов' }).locator('.cards-grid__item')
  await expect(tiles.nth(0)).toContainText('Decimal A')
  await expect(tiles.nth(0)).toContainText('10 ₽')
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
  await tiles.nth(0).getByRole('link').click()
  await expect(page.getByRole('heading', { name: 'Decimal A', exact: true })).toBeVisible()
  await expect(page.locator('.price-summary__primary')).toContainText('10 ₽')
  await expect(page.locator('.history-table tbody tr').first()).toContainText('10 ₽')
  const axisTicks = page.locator('.recharts-yAxis-tick-labels .recharts-cartesian-axis-tick-value')
  await expect(axisTicks.first()).toBeVisible()
  const axisLabels = await axisTicks.allTextContents()
  expect(axisLabels.every((label) => !label.includes(','))).toBe(true)
  expect(new Set(axisLabels).size).toBe(axisLabels.length)
  await page.locator('.recharts-line-dots .recharts-dot').first().hover()
  await expect(page.locator('.recharts-tooltip-wrapper')).toContainText('10 ₽')
  expect(errors).toEqual([])
})
