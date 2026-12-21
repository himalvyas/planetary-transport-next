// Exercise a running local studio with Playwright. Use --live for a real payload.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

async function test() {
  const target = process.argv[2];
  const url = target.endsWith('.html') ? require('node:url').pathToFileURL(path.resolve(target)).href : target;
  assert.match(url, /^(http:\/\/127\.0\.0\.1:\d+\/?|file:\/\/.*\.html)$/);
  const live = process.argv.includes('--live');
  const shots = process.env.STUDIO_SHOTS;
  const browser = await chromium.launch({headless:true, executablePath:process.env.BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:895},acceptDownloads:true});
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on('pageerror',err=>{errors.push(err.message);console.error(err.message);});
    page.on('request',r=>{if(!r.url().startsWith(url) && !r.url().startsWith('blob:')) errors.push(r.url());});
    const q = k=>page.locator('#'+k);
    const shot=async name=>{if(shots)await page.screenshot({path:path.join(shots,name+'.png'),fullPage:true});};
    await page.goto(url,{timeout:90000});
    await page.waitForFunction(()=>document.querySelector('#heading').textContent.includes('Mars'));
    await q('paths').focus();
    await page.keyboard.press(']');
    await page.waitForFunction(()=>document.querySelector('#detail').textContent.includes('track'));
    await q('home').click();
    await shot('studio');
    await q('particle').selectOption('neutron');
    await q('event').selectOption('0');
    await q('particle').selectOption('all');
    await q('event').selectOption('');
    for(const item of ['energy','radial','time','ground','layers']){
      await page.locator('[data-view="'+item+'"]').click();
      assert.ok(await q('plot').locator('svg rect').count());
      if(item==='energy')await shot('energy');
    }
    await page.locator('[data-view="tracks"]').click();
    const [file] = await Promise.all([page.waitForEvent('download'), q('export').click()]);
    const recipe = JSON.parse(await fs.readFile(await file.path(),'utf8'));
    assert.equal(recipe.base.body,'mars');
    if(shots) await fs.writeFile(path.join(shots,'recipe.json'),JSON.stringify(recipe));
    for(const width of [320,390,768,910,1440]){
      await page.setViewportSize({width,height:860});
      await page.evaluate(()=>new Promise(requestAnimationFrame));
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),'Page overflow '+width);
      if(width===390)await shot('phone');
    }
    if(live) {
      await q('pin').click();
      await page.locator('button[data-body="vacuum"]').click();
      await q('param-source').selectOption('gamma');
      await q('param-direction').selectOption('vertical');
      await q('param-events').fill('5');
      await page.getByText('Transport and recording',{exact:true}).click();
      await q('param-physics').selectOption('FTFP_BERT');
      await q('run').click();
      await page.waitForFunction(()=>document.querySelector('#notice').textContent.startsWith('Verified') ||
        document.querySelector('#notice').classList.contains('warn'),null,{timeout:180000});
      assert.match(await q('notice').innerText(),/^Verified/);
      assert.match(await q('heading').innerText(),/Vacuum · 5 events/);
      assert.match(await q('diff').innerText(),/body mars/);
      assert.equal(await q('stats').locator('strong').nth(1).textContent(),'5');
      await shot('vacuum');
      const [zip] = await Promise.all([page.waitForEvent('download'),q('export').click()]);
      assert.match(zip.suggestedFilename(), /vacuum.+zip$/);
      if(shots) await zip.saveAs(path.join(shots,'live.zip'));
      await q('run').click();
      await page.waitForFunction(()=>document.querySelector('#notice').innerText.includes('Reused'));
      console.log('Verified native vacuum run, comparison, result download and cache replay.');
    }
    assert.deepEqual(errors,[]);
    console.log('Verified all 6 views, keyboard navigation, settings download and 5 viewport widths.');
  } finally {await browser.close();}
}
test().catch(err=>{console.error(err);process.exitCode=1;});
