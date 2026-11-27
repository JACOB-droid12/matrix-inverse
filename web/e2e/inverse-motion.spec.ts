import {test,expect,type Page} from '@playwright/test';

async function view(page:Page){await page.locator('.workspace-preferences>summary').click();}
async function splitBlocks(page:Page){
 await view(page);
 await page.getByRole('checkbox',{name:'Separate matrix blocks',exact:true}).check();
 await page.keyboard.press('Escape');
}
async function load(page:Page,id:string){
 await page.getByRole('button',{name:/1 Enter matrix/}).click();
 await page.getByText('Choose an inverse example',{exact:true}).click();
 await page.getByRole('combobox',{name:'Example',exact:true}).selectOption(id);
 await page.getByRole('button',{name:'Load example matrix',exact:true}).click();
 await expect(page.locator('.inverse-verification')).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Find the inverse',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'Find the inverse',exact:true}).click();
 await expect(page.getByRole('button',{name:/2 Row operations/})).toBeEnabled();
 await page.getByRole('button',{name:/2 Row operations/}).click();
 await expect(page.getByRole('slider',{name:'Choose operation step'})).toBeVisible();
}
async function seek(page:Page,step:string){
 await page.getByRole('slider',{name:'Choose operation step'}).fill(step);
 await expect(page.getByLabel('Displayed step',{exact:true})).toHaveText(step);
 await expect(page.locator('.loading-label')).toHaveCount(0);
}
async function result(page:Page){
 const slider=page.getByRole('slider',{name:'Choose operation step'});
 await seek(page,(await slider.getAttribute('max'))!);
 await page.getByRole('button',{name:'View inverse result',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Your inverse is ready',exact:true})).toBeVisible();
}

test.beforeEach(async({page})=>{await page.goto('/inverse');});
test('all four curated examples follow the correct mathematical path',async({page})=>{
 await splitBlocks(page);
 const errors:string[]=[];const badResponses:string[]=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.url().includes('/api/')&&r.status()>=400)badResponses.push(r.status()+' '+r.url());});
 for(const id of ['starter','swap','fractions','singular']){
  await load(page,id);
  if(id==='swap'){
   await seek(page,'1');await expect(page.locator('.operation-swap')).toHaveCount(2);
  }
  if(id==='singular'){
   await expect(page.getByRole('heading',{name:'This matrix has no inverse',exact:true})).toBeVisible();
   await expect(page.locator('.inverse-extraction-visual')).toHaveCount(0);
   await expect(page.locator('.inverse-verification')).toHaveCount(0);
   await expect(page.getByRole('heading',{name:'See why reduction stops',exact:true})).toBeVisible();
  }else{
   if(id==='fractions'){await view(page);await page.getByLabel('Display',{exact:true}).selectOption('decimal');await page.keyboard.press('Escape');}
   await result(page);
   await page.getByText('See how the inverse was extracted',{exact:true}).click();
   await expect(page.locator('.inverse-extraction-visual')).toBeVisible();
   const right=await page.locator('.extraction-right').allTextContents();
   const inverse=await page.locator('.extracted-inverse td').allTextContents();
   expect(right).toEqual(inverse);
   await page.locator('.inverse-verification>summary').click();
   await expect(page.getByText('Matches the identity entry exactly.',{exact:true})).toBeVisible();
   await page.getByLabel('Multiplication order').selectOption('reverse');
   await page.getByRole('button',{name:'Inspect product row 1, column 2',exact:true}).click();
   await expect(page.getByText('The selected off-diagonal entry must equal 0.')).toBeVisible();
   await expect(page.getByText('Matches the identity entry exactly.',{exact:true})).toBeVisible();
  }
 }
 expect(errors).toEqual([]);expect(badResponses).toEqual([]);
});

test('rapid seek, source preservation, view changes and reduced motion settle correctly',async({page})=>{
 await splitBlocks(page);
 await load(page,'starter');
 const slider=page.getByRole('slider',{name:'Choose operation step'});
 await slider.fill('1');await slider.fill('3');await slider.fill('2');
 await expect(page.getByLabel('Displayed step',{exact:true})).toHaveText('2');
 await expect(page.locator('.operation-replace')).toHaveCount(2);
 await page.locator('.replacement-equation>summary').first().click();
 await expect(page.locator('.replacement-equation').first()).toContainText('stays unchanged');
 await expect(page.locator('.source-transfer').first()).toBeHidden();
 await view(page);await page.getByRole('checkbox',{name:'Separate matrix blocks',exact:true}).uncheck();await expect(page.getByRole('checkbox',{name:'Separate matrix blocks',exact:true})).not.toBeChecked();await page.keyboard.press('Escape');
 await expect(page.locator('.matrix-trace-figure:visible')).toHaveCount(1);
 await expect(page.getByLabel('Displayed step',{exact:true})).toHaveText('2');
 await view(page);await page.getByRole('combobox',{name:/^Motion/}).selectOption('reduced');await page.keyboard.press('Escape');
 await expect(page.locator('.source-transfer')).toBeHidden();
 await expect(page.locator('.replacement-equation>summary')).toBeVisible();
 await seek(page,'0');await expect(page.locator('.operation-overlay')).toHaveCount(0);
 await expect(page.locator('.identity-checklist')).toContainText('0 of 2');
});

test('pause/resume and speed changes preserve one operation and clear transfer copies',async({page})=>{
 await splitBlocks(page);
 await load(page,'starter');
 await view(page);await page.getByLabel('Teaching transitions').check();await page.getByRole('combobox',{name:/^Playback/}).selectOption('single');await page.keyboard.press('Escape');
 await seek(page,'1');
 const sourceCells=page.locator('.matrix-trace-figure:visible').first().locator('tr[data-row="0"] .trace-cell-button');
 const sourceBefore=await sourceCells.allTextContents();
 await page.getByRole('button',{name:'Play row operations',exact:true}).click();
 await expect(page.getByLabel('Displayed step',{exact:true})).toHaveText('2');
 await expect(page.locator('.teaching-status')).toHaveAttribute('data-progress',/0\.[5-8]/);
 await page.getByRole('button',{name:'Pause playback',exact:true}).click();
 await expect(page.locator('.source-transfer').first()).toBeVisible();
 expect(await sourceCells.allTextContents()).toEqual(sourceBefore);
 expect(await page.locator('.matrix-trace-figure:visible').first().locator('tr.is-operation-source').evaluate(el=>getComputedStyle(el).transform)).toBe('none');
 await page.locator('.matrix-blocks').screenshot({path:'../output/playwright/inverse-source-transfer.png'});
 const paused=await page.locator('.teaching-status').getAttribute('data-progress');
 await page.waitForTimeout(200);expect(await page.locator('.teaching-status').getAttribute('data-progress')).toBe(paused);
 await page.getByText('Playback options',{exact:true}).click();
 await page.getByLabel('Speed',{exact:true}).selectOption('2');
 await page.getByRole('button',{name:'Resume row operations',exact:true}).click();
 await expect(page.locator('.teaching-status')).toHaveAttribute('data-progress','1.000');
 await expect(page.locator('.source-transfer').first()).toBeHidden();
 await expect(page.getByLabel('Displayed step',{exact:true})).toHaveText('2');
 await page.setViewportSize({width:1100,height:900});
 await expect(page.locator('.source-transfer').first()).toBeHidden();
 await seek(page,'0');await expect(page.locator('.source-transfer')).toHaveCount(0);
});

test('saved session restores its exact trace position',async({page})=>{
 await load(page,'fractions');await seek(page,'2');
 const download=page.waitForEvent('download');await page.getByRole('button',{name:'Save session',exact:true}).click();
 const file=await download;const path=await file.path();
 await seek(page,'0');await page.locator('input[type=file]').setInputFiles(path!);
 await expect(page.getByLabel('Displayed step',{exact:true})).toHaveText('2');
 await expect(page.locator('.loading-label')).toHaveCount(0);
});

test('proof failure has a working retry, and input changes remove old evidence',async({page})=>{
 await load(page,'starter');await result(page);
 let fail=true;
 await page.route('**/result?*',async route=>{
  if(fail){await route.fulfill({status:410,contentType:'application/json',body:JSON.stringify({error:{code:'expired',message:'Result expired.'}})});}else await route.continue();
 });
 await page.locator('.inverse-verification>summary').click();
 await expect(page.getByRole('alert')).toContainText('Recalculate');
 fail=false;await page.getByRole('button',{name:'Retry exact evidence',exact:true}).click();
 await expect(page.getByText('Matches the identity entry exactly.',{exact:true})).toBeVisible();
 await load(page,'swap');await expect(page.locator('.proof-expansion')).toHaveCount(0);
});

test('desktop themes render extraction without document overflow',async({page})=>{
 await load(page,'fractions');await result(page);
 await page.getByText('See how the inverse was extracted',{exact:true}).click();
 for(const theme of ['light','dark']){
  if(theme==='dark'){await view(page);await page.getByRole('button',{name:'Switch to dark theme',exact:true}).click();await page.keyboard.press('Escape');}
  await page.waitForTimeout(800);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.locator('.inverse-extraction-visual').screenshot({path:'../output/playwright/inverse-extraction-'+theme+'.png'});
 }
});

 test('inverse copy and exact report downloads remain available',async({page})=>{
  await load(page,'starter');await result(page);
  await view(page);
  await page.getByLabel('Display',{exact:true}).selectOption('decimal');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('region',{name:/Inverse A⁻¹ matrix/})).toContainText('0.6');
  await page.route('**/result?*',route=>route.abort());
  await page.getByRole('button',{name:'Copy inverse',exact:true}).click();
  await page.getByText('Selectable inverse',{exact:true}).click();
  await expect(page.getByLabel('Inverse text',{exact:true})).toHaveValue('3/5\t-1/5\n-1/5\t2/5');
  await page.unroute('**/result?*');
  await page.locator('.export-disclosure>summary').click();
  const pending=page.waitForEvent('download');
  await page.getByRole('button',{name:'Download text',exact:true}).click();
  const file=await pending;expect(await file.failure()).toBeNull();
  await file.saveAs('../output/playwright/inverse-motion-report.txt');
 });

