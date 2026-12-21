// Optional end-to-end check against the actual standalone HTML file.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

async function main() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:1280, height:820}, acceptDownloads:true});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      if (/^https?:/.test(request.url())) errors.push('Unexpected network request');
    });
    const file = process.argv[2] || path.resolve('docs/index.html');
    await page.goto(pathToFileURL(file).href);
    const button = name => page.getByRole('button', {name});
    const table = page.locator('#ringTable tbody');
    const whole = page.locator('#wholeTable tbody');
    const metric = page.locator('#metric');
    const slider = page.locator('#ring');
    assert.match(await table.innerText(), /87,015/);
    assert.match(await whole.innerText(), /3\.6329/);
    assert.match(await page.locator('#energyNote').innerText(), /44,968/);
    assert.equal(await page.locator('#plot svg').count(), 1);
    await slider.focus();
    await page.keyboard.press('End');
    assert.equal(await slider.inputValue(), '49');
    assert.match(await page.locator('#bandNote').innerText(), /No observations/);
    const plot = page.locator('#plot');
    const bounds = await plot.boundingBox();
    await plot.click({position:{x:49+(bounds.width-64)*.51, y:100}});
    assert.equal(await slider.inputValue(), '25');
    await page.locator('#body').selectOption('mars');
    assert.ok(await page.locator('#spectrum rect').count() > 0);
    for (const particle of ['Neutrons', 'Gamma rays']) {
      await button(particle).click();
      for (const direction of ['Upward', 'Downward']) {
        await button(direction).click();
        for (const view of ['cumulative', 'coverage', 'proxy']) {
          await metric.selectOption(view);
          assert.equal(await table.locator('tr').count(), 3);
          assert.equal(await whole.locator('tr').count(), 3);
          assert.doesNotMatch([await table.innerText(), await whole.innerText(), await page.locator('#bandNote').innerText()].join(' '), /NaN|Infinity|undefined/);
          assert.doesNotMatch(await plot.innerHTML(), /NaN|Infinity|undefined/);
        }
      }
    }
    const download = page.waitForEvent('download');
    await button('Export CSV').click();
    const fileEvent = await download;
    assert.equal(fileEvent.suggestedFilename(), 'gamma-down.csv');
    const csv = await fs.readFile(await fileEvent.path(), 'utf8');
    assert.equal(csv.trim().split('\n').length, 151);
    assert.match(csv, /earth,gamma,down,0,0,980,41345,/);
    await metric.selectOption('ground');
    assert.equal(await button('Gamma rays').isDisabled(), true);
    assert.equal(await page.locator('#energy').isVisible(), false);
    for (const width of [320, 390, 768, 960, 1440]) {
      await page.setViewportSize({width, height:850});
      for (const view of ['ground','proxy','cumulative']) {
        await metric.selectOption(view);
        await page.evaluate(() => new Promise(requestAnimationFrame));
        const fits = await page.evaluate(() =>
          document.documentElement.scrollWidth <= innerWidth &&
          Array.from(document.querySelectorAll('.table-scroll')).every(t => t.scrollWidth <= t.clientWidth + 1));
        assert.ok(fits, 'Layout overflow at width ' + width + ' and view ' + view);
      }
    }
    assert.deepEqual(errors, []);
    console.log('Passed offline controls, data export, charts, keyboard navigation and five screen widths.');
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
