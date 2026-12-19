'use strict';
// Optional browser check; runtime has no Playwright dependency.
// PROMAGA_SOURCE=. PROMAGA_BROWSERS_MODULE=playwright node scripts/verify_workbench_ui.cjs
const assert = require('node:assert/strict');
const { once } = require('node:events');
const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require(process.env.PROMAGA_BROWSERS_MODULE || '../web/node_modules/playwright');

const src = path.resolve(process.env.PROMAGA_SOURCE || process.cwd());
const python = process.env.PROMAGA_PYTHON || 'python';
const browserArgs = [
  '--disable-background-networking', '--disable-sync',
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost',
];
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMQSgn6DwADHAHIy8uUlgAAAABJRU5ErkJggg==', 'base64');
const REPLACEMENT_PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4/5/hPwAH/QL+ppTFtAAAAABJRU5ErkJggg==', 'base64');
const tabs = ['基础信息', '设备与服务', '待办', '项目材料', '模板与绑定', '直出与归档'];
const ledgers = {
  '设备与服务':'设备与服务明细', '待办':'项目待办', '项目材料':'项目材料', '直出与归档':'生成记录',
};
const exact = name => ({ name, exact: true });
function button(p, name) {
  // Ant may add a typographic space to two-character Chinese button captions.
  const spaced = /^[\u4e00-\u9fff]{2}$/.test(name) ? new RegExp('^'+[...name].join('\\s*')+'$') : name;
  return p.getByRole('button', exact(spaced));
}
function text(p, value) { return p.getByText(value, { exact: true }); }
async function focused(p, locator) {
  await p.waitForFunction(el => document.activeElement === el, await locator.elementHandle());
}
async function widthFits(p) {
  const sizes = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
  assert(sizes[0] <= sizes[1], 'document spills horizontally: '+sizes.join(' > '));
}
async function ledger(p,name) {
  const panel=p.getByRole('tabpanel');
  const area = name === '直出与归档' ? panel.locator('section[aria-labelledby=archive-title]') : panel;
  const ant=area.locator('.ant-table');
  await ant.waitFor();
  const table=ant.locator('table').first();
  await table.waitFor();
  const minHeaderCount=await p.evaluate(()=>innerWidth<650?2:3);
  assert((await table.locator('thead th').count())>=minHeaderCount,
    name+': Ant Table must have semantic column headings');
  assert((await table.locator('tbody > tr').count())>0,name+': test needs a record');
  assert.equal(await panel.locator('article.record').count(),0,'cards cannot replace ledger rows');
  return table;
}
async function pick(p,scope,label,option) {
  const field=scope.getByRole('combobox',exact(label==='项目方向'?/^\*?\s*项目方向$/:label));
  await field.waitFor();
  assert(await field.evaluate(n=>!!n.closest('.ant-select')),label+' must be an Ant Select');
  await field.scrollIntoViewIfNeeded();
  await field.focus();
  await p.keyboard.press('ArrowDown');
  // Scope to the popup this input actually controls; another popup may be fading out.
  const controls=await field.getAttribute('aria-controls');
  assert(controls,label+' must identify its own Ant listbox');
  const popup=p.locator('.ant-select-dropdown').filter({
    has:p.locator('[id='+JSON.stringify(controls)+']'),
  });
  const optionCells=popup.locator('.ant-select-item-option-content');
  await popup.getByText(option,{exact:true}).first().waitFor();
  const target=(await optionCells.allTextContents()).findIndex(content=>content.trim()===option);
  assert(target>=0,'visible Ant option '+option);
  const active=await field.getAttribute('aria-activedescendant');
  const from=Number(active?.split('_').at(-1));
  assert(Number.isSafeInteger(from),'Ant identifies the current option for keyboard users');
  for(let i=0;i<Math.abs(target-from);i++) await p.keyboard.press(target>from?'ArrowDown':'ArrowUp');
  await p.keyboard.press('Enter');
  await p.waitForFunction(el=>el.getAttribute('aria-expanded')==='false',await field.elementHandle());
}
async function settleProject(p, heading) {
  await p.getByRole('heading', exact(heading)).waitFor();
}
async function chooseTab(p, name) {
  const tab = p.getByRole('tab', exact(name));
  await tab.click();
  assert.equal(await tab.getAttribute('aria-selected'), 'true');
  await p.getByRole('tabpanel').waitFor();
  await widthFits(p);
}
async function startApp(tmp) {
  const p = spawn(python, ['-m','promaga','--host','127.0.0.1','--port','0','--data',tmp], {
    cwd:src, stdio:['ignore','pipe','pipe'], env:{ ...process.env, PYTHONDONTWRITEBYTECODE:'1' },
  });
  let out = '', err = '';
  p.stderr.on('data', b => { err += b; });
  try {
    const port = await new Promise((resolve,reject) => {
      const timeout = setTimeout(() => reject(Error('Could not start Promaga: '+err)), 15000);
      const finish = (fn,v) => {clearTimeout(timeout); fn(v);};
      p.on('error', e => finish(reject,e));
      p.on('exit', code => finish(reject,Error('Promaga exited '+code+': '+err)));
      p.stdout.on('data', b => { out+=b; const m=out.match(/http:\/\/127\.0\.0\.1:\d+/); if(m) finish(resolve,m[0]); });
    });
    return [p,port];
  } catch(e) { p.kill(); throw e; }
}

async function verifyProjectSwitch(p, context, base) {
  await p.setViewportSize({width:1440,height:980});
  await chooseTab(p,'基础信息');
  const currentId=await p.locator('.project-link[aria-current=true]').getAttribute('data-project');
  const before=(await (await context.request.get(base+'/api/projects/'+currentId)).json()).project;
  const add=await context.request.post(base+'/api/projects',{
    headers:{'X-Promaga':'1'},data:{name:'合成项目 · 单独切换校验',code:'UX-SECOND',fields:{},items:[]},
  });
  assert(add.ok(),'create independent synthetic project');
  const other=(await add.json()).project;
  const otherUrl=base+'/api/projects/'+other.id;
  const otherRow=p.locator('[data-project="'+other.id+'"]');
  const search=p.locator('#filter');
  await search.fill(other.code);
  await otherRow.waitFor();
  await search.fill('');
  await p.locator('[data-project="'+before.id+'"]').waitFor();

  let release;
  const held=new Promise(r=>{release=r;});
  const delay=async route=>{
    if(route.request().method()!=='GET') return route.fallback();
    await held;
    await route.fallback();
  };
  const writes=[];
  const onWrite=r=>{if(r.method()==='PUT' && /^\/api\/projects\/[^/]+$/.test(new URL(r.url()).pathname)) writes.push(r.url());};
  p.on('request',onWrite);
  await p.route(otherUrl,delay);
  try {
    const pending=p.waitForRequest(r=>r.method()==='GET'&&r.url()===otherUrl);
    await otherRow.click();
    await pending;
    await button(p,'编辑基础信息').click();
    const editor=p.getByRole('dialog',exact('编辑项目档案'));
    const name=editor.locator('#project-edit-name');
    assert.equal(await name.inputValue(),before.name);
    await name.fill('草稿留在原项目');
    await editor.locator('#project-edit-code').fill('UX-UNSAVED');
    release();
    await p.locator('main h1').getByText(other.name,{exact:true}).waitFor();
    await button(editor,'保存').click();
    await editor.getByText(/当前项目已切换/).waitFor();
    assert.equal(writes.length,0,'old draft may never issue a write to a different project');
    assert.equal(await name.inputValue(),'草稿留在原项目','do not discard the unsaved draft');
    await p.keyboard.press('Escape');
    await editor.waitFor({state:'hidden'});
    const original=(await (await context.request.get(base+'/api/projects/'+before.id)).json()).project;
    const second=(await (await context.request.get(otherUrl)).json()).project;
    assert.equal(original.name,before.name);
    assert.equal(second.name,other.name);
    await button(p,'编辑基础信息').click();
    await name.fill('合成项目 · 重新打开再保存');
    await button(editor,'保存').click();
    await editor.waitFor({state:'hidden'});
    assert.equal(writes.length,1);
    assert.equal(writes[0],otherUrl);
    other.name='合成项目 · 重新打开再保存';
    await settleProject(p,other.name);
  } finally {
    release();
    p.off('request',onWrite);
    await p.unroute(otherUrl,delay);
  }

  let active=other;
  for(const width of [390,320]) {
    const target=active.id===other.id ? before:other;
    await p.setViewportSize({width,height:844});
    const toggle=button(p,'切换项目');
    await toggle.click();
    assert.equal(await toggle.getAttribute('aria-expanded'),'true');
    const row=p.locator('[data-project="'+target.id+'"]');
    await row.focus();
    const targetUrl=base+'/api/projects/'+target.id;
    const fail=async route=>route.request().method()==='GET'
      ? route.fulfill({status:503,json:{error:'合成项目切换暂未成功。'}}) : route.fallback();
    await p.route(targetUrl,fail);
    try {
      await p.keyboard.press('Enter');
      await text(p,'合成项目切换暂未成功。').waitFor();
      assert.equal(await toggle.getAttribute('aria-expanded'),'true');
      await focused(p,row);
      await settleProject(p,active.name);
    } finally { await p.unroute(targetUrl,fail); }
    await p.keyboard.press('Enter');
    await settleProject(p,target.name);
    await focused(p,p.getByRole('tab',exact('基础信息')));
    assert.equal(await toggle.getAttribute('aria-expanded'),'false');
    await toggle.click();
    await search.focus();
    await p.keyboard.press('Escape');
    await focused(p,toggle);
    assert.equal(await toggle.getAttribute('aria-expanded'),'false');
    await widthFits(p);
    active=target;
  }
}


async function verifyBatchGeneration(p,context,base) {
  const post=async (url,data,method='POST')=>{
    const res=await context.request.fetch(base+url,{method,headers:{'X-Promaga':'1'},data});
    assert(res.ok(),await res.text());
    return res.json();
  };
  const doc=await (await context.request.get(base+'/api/samples/docx')).body();
  const excel=await (await context.request.get(base+'/api/samples/xlsx')).body();
  const upload=async (name,bytes,bind=true)=>{
    const {template}=await post('/api/templates',{name,data:bytes.toString('base64')});
    if(bind) {
      const bindings=Object.fromEntries(template.markers.map(m=>[m.key,template.bindings[m.key]||{kind:'blank'}]));
      await post('/api/templates/'+template.id+'/bindings',{expected_revision:template.revision,bindings},'PUT');
    }
    return template;
  };
  const older=await upload('batch-second-page.docx',doc);
  for(let i=0;i<20;i++)await upload('batch-unbound-'+i+'.docx',doc,false);
  const spare=await upload('batch-still-queued.docx',doc);
  const recent=await upload('batch-first-page.xlsx',excel);
  const projectId=await p.locator('.project-link[aria-current=true]').getAttribute('data-project');
  const endpoint=base+'/api/projects/'+projectId+'/generate';
  const archive=async id=>(await (await context.request.get(base+'/api/projects/'+id+'/outputs?page_size=100')).json()).outputs;
  await chooseTab(p,'直出与归档');
  const list=p.getByTestId('output-template-list');
  const toolbar=p.getByTestId('template-generation-toolbar');
  const run=button(toolbar,'生成');
  const row=template=>list.getByRole('row').filter({has:text(p,template.name)});
  const result=(template,state)=>p.locator('[data-testid=generation-result-row][data-status="'+state+'"]').filter({hasText:template.name});
  const page=num=>p.getByRole('tabpanel').locator('.ant-pagination-item-'+num);
  await row(recent).waitFor();
  assert(await run.isDisabled(),'empty selection cannot start a batch');
  const unbound=list.getByRole('row').filter({hasText:'batch-unbound-19.docx'});
  assert(await unbound.getByRole('checkbox').isDisabled(),'binding is required before selection');
  await row(recent).getByRole('checkbox').focus();
  await p.keyboard.press('Space');
  assert(await row(recent).getByRole('checkbox').isChecked());
  await page(2).click();
  await row(older).getByRole('checkbox').check();
  await widthFits(p);
  assert(await run.isEnabled(),'selections on different pages aggregate');

  const requests=[],responses=new Map();
  let rejectRecent=true, loseOlder=false;
  const inject=async route=>{
    const req=route.request();
    if(req.method()!=='POST') return route.fallback();
    const record=req.postDataJSON();requests.push(record.template_id);
    assert.deepEqual(record.signatures||{},{});assert.notEqual(record.signature_confirmed,true);
    if(record.template_id===recent.id&&rejectRecent) {
      return route.fulfill({status:400,json:{error:'合成模板暂不能出件，请修正后重试。'}});
    }
    const res=await route.fetch();
    assert(res.ok(),await res.text());
    responses.set(record.template_id,(await res.json()).output);
    if(record.template_id===older.id&&loseOlder) return route.abort('failed');
    await route.fulfill({response:res});
  };
  await p.route(endpoint,inject);
  try {
    // Dispatch both clicks immediately while the same batch has no response.
    await run.evaluate(button=>{button.click();button.click();});
    await result(older,'succeeded').waitFor();
    await result(recent,'failed').waitFor();
    assert.equal(await p.getByRole('dialog').count(),0);
    assert.equal(requests.length,2,'double click cannot enqueue the same batch twice');
    assert.deepEqual(new Set(requests),new Set([older.id,recent.id]));
    const first=responses.get(older.id);
    assert.equal(first.kind,'docx');
    const download=async template=>{
      const out=responses.get(template.id);
      const link=result(template,'succeeded').locator('a[href="/api/outputs/'+out.id+'/download"]');
      const pending=p.waitForEvent('download');
      await link.click();
      const actual=await pending;
      assert.equal(actual.suggestedFilename(),out.name);
      const bytes=await fs.readFile(await actual.path());
      assert.equal(bytes.subarray(0,2).toString(),'PK');
      assert(!bytes.includes(Buffer.from((out.kind==='docx'?'word':'xl')+'/media/')),'ordinary batch never embeds PNG');
    };
    await download(older);
    assert.equal((await archive(projectId)).filter(item=>item.template_name===recent.name).length,0,
      'a confirmed failed item must not create an archive');
    rejectRecent=false;
    await button(result(recent,'failed'),'重试').click();
    await result(recent,'succeeded').waitFor();
    assert.equal(responses.get(recent.id).kind,'xlsx');
    await download(recent);
    assert.equal(requests.filter(id=>id===older.id).length,1,'retry only re-runs the failed item');
    assert.equal(requests.filter(id=>id===recent.id).length,2);
    assert.equal((await archive(projectId)).filter(item=>item.template_name===recent.name).length,1);

    // The service really commits the next file, but the browser never receives its receipt.
    loseOlder=true;
    if(!await row(older).isVisible())await page(2).click();
    const again=button(row(older),'生成');
    await again.click();
    await result(older,'uncertain').waitFor();
    assert.equal(await button(result(older,'uncertain'),'重试').count(),0);
    const accepted=responses.get(older.id);
    assert.notEqual(accepted.id,first.id);
    assert((await archive(projectId)).some(record=>record.id===accepted.id));
    const uncertainDialog=p.getByRole('dialog',exact('核对生成记录'));
    await again.click();
    await uncertainDialog.waitFor();
    await button(uncertainDialog,'返回查看').click();
    await uncertainDialog.waitFor({state:'hidden'});
    assert(await row(older).getByRole('checkbox').isDisabled(),'unknown result cannot join a new batch');
    await chooseTab(p,'基础信息');
    await chooseTab(p,'直出与归档');
    await page(2).click();
    await button(row(older),'生成').click();
    await uncertainDialog.waitFor();
    assert.equal(requests.filter(id=>id===older.id).length,2,'unknown result is not blindly resubmitted');
    await button(uncertainDialog,'返回查看').click();
    await uncertainDialog.waitFor({state:'hidden'});
  } finally { await p.unroute(endpoint,inject); }

  await page(1).click();
  await row(recent).getByRole('checkbox').check();
  await row(spare).getByRole('checkbox').check();
  let committed,release;
  const committedPromise=new Promise(r=>committed=r);
  const held=new Promise(r=>release=r);
  const oldQueue=[];
  const pause=async route=>{
    const req=route.request();
    if(req.method()!=='POST')return route.fallback();
    oldQueue.push(req.postDataJSON().template_id);
    const res=await route.fetch();
    assert(res.ok(),await res.text());
    const {output}=await res.json();
    committed(output);
    await held;
    await route.fulfill({response:res});
  };
  await p.route(endpoint,pause);
  try {
    await run.click();
    let due;const out=await Promise.race([committedPromise,new Promise((_,reject)=>{due=setTimeout(()=>reject(Error('first batch file not committed')),6000);})]).finally(()=>clearTimeout(due));
    await button(p,'切换项目').click();
    const other=p.locator('.project-link[aria-current=false]').first();
    const otherId=await other.getAttribute('data-project');
    const otherCaption=await other.locator('.project-name').innerText();
    await other.click();
    await settleProject(p,otherCaption);
    release();
    await chooseTab(p,'直出与归档');
    assert(await run.isDisabled(),'new project has no old selection');
    await p.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
    assert.equal(oldQueue.length,1,'must not send remaining items after project switch');
    assert.equal(await p.getByTestId('direct-output').locator('a[href="/api/outputs/'+out.id+'/download"]').count(),0);
    assert((await archive(projectId)).some(record=>record.id===out.id));
    assert(!(await archive(otherId)).some(record=>record.id===out.id));
  } finally { release();await p.unroute(endpoint,pause); }
}


async function verifyStartupAndLedger(p,context,base) {
  await p.setViewportSize({width:390,height:844});
  await p.locator('#new-project').click();
  const create=p.getByRole('dialog');
  await create.waitFor();
  assert(!(await create.locator('#project-edit-code').isVisible()),'optional project code starts folded');
  await create.locator('#project-edit-name').fill('合成启动资料 · 对乙方');
  await pick(p,create,'项目方向','对乙方');
  await create.locator('#project-edit-party_a').fill('合成甲方');
  await create.locator('#project-edit-party_b').fill('合成乙方');
  await create.locator('#project-edit-contract_no').fill('CONTRACT-019');
  await create.locator('#project-edit-order_no').fill('ORDER-019');
  await create.locator('#project-edit-order_amount').fill('0');
  await create.locator('#project-edit-tax_rate').fill('13.25');
  const createResponse=p.waitForResponse(r=>r.request().method()==='POST'&&r.url()===base+'/api/projects'&&r.ok());
  await button(create,'保存').click();
  const {project}=await (await createResponse).json();
  assert.equal(project.direction,'party_b');
  assert.equal(project.order_no,'ORDER-019');
  assert.equal(project.contract_no,'CONTRACT-019');
  assert.equal(project.order_amount,'0');
  assert.equal(project.tax_rate,'13.25');
  assert.equal(project.amount,'','no invented or calculated old project amount');
  assert.match(project.code,/^PRJ-[0-9a-f]{12}$/i);
  await create.waitFor({state:'hidden'});
  await settleProject(p,project.name);
  await widthFits(p);

  const path='/api/projects/'+project.id;
  const read=async()=>(await (await context.request.get(base+path)).json()).project;
  const arm=()=>p.waitForResponse(r=>r.request().method()==='PUT'&&r.url()===base+path&&r.ok());
  await p.setViewportSize({width:320,height:844});
  await chooseTab(p,'设备与服务');
  await button(p,'登记条目').click();
  const detail=p.getByRole('dialog');
  await detail.getByLabel('名称（必填）').fill('隔离合成设备');
  await detail.getByLabel('数量',{exact:true}).fill('2');
  await detail.getByLabel('单价',{exact:true}).fill('8.75');
  await detail.getByLabel('明细金额',{exact:true}).fill('19.80');
  await detail.getByLabel('税率（%）',{exact:true}).fill('0');
  const jpeg=Buffer.from(await p.evaluate(()=>{
    const c=document.createElement('canvas');c.width=50;c.height=25;
    const ctx=c.getContext('2d');ctx.fillStyle='#228a80';ctx.fillRect(0,0,50,25);
    ctx.fillStyle='#ddddaa';ctx.fillRect(16,5,12,14);
    return c.toDataURL('image/jpeg',.8).split(',')[1];
  }),'base64');
  await detail.locator('input[type=file]').setInputFiles({name:'device-synthetic.jpg',mimeType:'image/jpeg',buffer:jpeg});
  const insert=arm();
  await button(detail,'保存').click();
  const device=(await (await insert).json()).project.items[0];
  assert.equal(device.line_amount,'19.80');
  assert.equal(device.tax_rate,'0');
  assert.equal(device.quantity,'2');
  assert.equal(device.unit_price,'8.75');
  assert.match(device.image_id,/^[a-f0-9]{32}$/);
  assert(!Object.hasOwn(device,'image_data'),'project JSON must never contain the photo bytes');
  await detail.waitFor({state:'hidden'});
  const imagePath=path+'/device-images/'+device.image_id;
  const response=await context.request.get(base+imagePath);
  assert(response.ok(),await response.text());
  const image=await response.body();
  assert.equal(response.headers()['content-type'],'image/png');
  assert.equal(image.subarray(0,8).toString('hex'),'89504e470d0a1a0a');
  const table=await ledger(p,'设备与服务');
  const deviceRow=table.getByRole('row').filter({has:text(p,'隔离合成设备')});
  await button(deviceRow,'查看图片').click();
  const preview=p.getByRole('dialog');
  await preview.waitFor();
  await preview.locator('img').waitFor();
  await p.waitForFunction(el=>el.complete && el.naturalWidth===50,await preview.locator('img').elementHandle());
  await widthFits(p);
  await p.keyboard.press('Escape');
  await preview.waitFor({state:'hidden'});

  await button(deviceRow,'编辑').click();
  await detail.getByLabel('明细金额',{exact:true}).fill('21.00');
  const edit=arm();
  await button(detail,'保存').click();
  const saved=(await (await edit).json()).project;
  assert.equal(saved.items[0].line_amount,'21.00');
  assert.equal(saved.items[0].image_id,device.image_id,'updating amounts does not change the image');
  assert.deepEqual((await (await context.request.get(base+imagePath)).body()),image);
  await detail.waitFor({state:'hidden'});

  await button(p,'登记条目').click();
  await pick(p,detail,'类型','服务');
  assert.equal(await detail.locator('input[type=file]').count(),0,'services do not get a device image control');
  await detail.getByLabel('名称（必填）').fill('隔离合成服务');
  await detail.getByLabel('明细金额',{exact:true}).fill('20.01');
  await detail.getByLabel('税率（%）',{exact:true}).fill('6');
  const addService=arm();
  await button(detail,'保存').click();
  await addService;
  await detail.waitFor({state:'hidden'});
  const final=await read();
  assert.equal(final.items[1].type,'service');
  assert.equal(final.items[1].line_amount,'20.01');
  assert.equal(final.items[1].tax_rate,'6');
  assert(!final.items[1].image_id);
  assert.equal(final.order_amount,'0','line item edits cannot overwrite the startup order amount');
  assert.equal(final.tax_rate,'13.25');
  await p.setViewportSize({width:1440,height:980});
  await chooseTab(p,'基础信息');
  await text(p,'CONTRACT-019').waitFor();
  await widthFits(p);
}


async function main() {
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), 'promaga-ui-'));
  let server, browser;
  const errors = [], external = [];
  try {
    let base;
    [server,base] = await startApp(tmp);
    browser = await chromium.launch({
      args: browserArgs, executablePath:process.env.PROMAGA_BROWSER || undefined,
    });
    const context = await browser.newContext({
      viewport:{width:1440,height:980}, locale:'zh-CN', timezoneId:'Asia/Shanghai',
      reducedMotion:'reduce', acceptDownloads:true,
    });
    await context.addInitScript(() => {
      globalThis.__promagaCspViolations = [];
      document.addEventListener('securitypolicyviolation', event => {
        globalThis.__promagaCspViolations.push(event.violatedDirective);
      });
    });
    context.on('page', p => p.on('pageerror', e => errors.push(e.message)));
    await context.route('**/*', async r => {
      if(new URL(r.request().url()).origin !== base) {
        external.push(r.request().url()); return r.abort();
      }
      await r.continue();
    });
    const p = await context.newPage();
    p.setDefaultTimeout(6000);

    // Hold the actual project-list read, then let it complete normally.
    let resume;
    const hold = new Promise(r => { resume=r; });
    const listRoute='**/api/projects?*';
    const delay=async r => { await hold; await r.fallback(); };
    await p.route(listRoute,delay);
    await p.goto(base+'/',{waitUntil:'domcontentloaded'});
    await p.locator('meta[name=promaga-ui]').waitFor({state:'attached'});
    const versionMarker=await p.locator('meta[name=promaga-ui]').getAttribute('content');
    assert.match(versionMarker,/^vue@[0-9.]+;ant-design-vue@[0-9.]+$/);
    assert.equal(await p.locator('#app').getAttribute('data-vue-version'),versionMarker.split(';')[0].slice(4));
    await p.locator('.ant-spin-spinning,[aria-busy=true]').first().waitFor();
    resume();
    await text(p,'这里还没有项目。').waitFor();
    await p.unroute(listRoute,delay);

    const create = button(p,'创建项目');
    const dialog=p.getByRole('dialog');
    const close=async () => { await p.keyboard.press('Escape'); await dialog.waitFor({state:'hidden'}); };
    const save=async () => { await button(dialog,'保存').click(); };
    await create.click();
    await dialog.waitFor();
    await dialog.locator('.ant-form').waitFor();
    await focused(p,dialog.locator('#project-edit-name'));
    assert(await dialog.evaluate(n=>n.matches('.ant-modal,.ant-modal-wrap')||!!n.closest('.ant-modal')||!!n.querySelector('.ant-modal')));
    await close();
    await focused(p,create);
    await create.click();
    await dialog.locator('#project-edit-name').fill('合成项目 · 交付工作台');
    await save();
    await dialog.locator('.ant-form-item-explain-error,.ant-alert-error').first().waitFor();
    await pick(p,dialog,'项目方向','对甲方');
    await dialog.locator('#project-edit-party_a').fill('演示甲方');
    await dialog.locator('#project-edit-party_b').fill('演示乙方');
    await dialog.locator('#project-edit-contract_no').fill('CONTRACT-DEMO');
    await dialog.locator('#project-edit-order_no').fill('ORDER-DEMO');
    await dialog.locator('#project-edit-order_amount').fill('2500.65');
    await dialog.locator('#project-edit-tax_rate').fill('0');
    await dialog.getByText('更多项目资料（选填）',{exact:true}).click();
    await dialog.locator('#project-edit-code').fill('UX-DEMO');
    await dialog.locator('#project-edit-amount').fill('88.12');
    await save();
    await dialog.waitFor({state:'hidden'});
    await settleProject(p,'合成项目 · 交付工作台');
    // The opener is replaced by the selected tab when the project opens.
    await focused(p,p.getByRole('tab',exact('基础信息')));

    // Confirm roving tabindex and wrapping via real keyboard. Only selected tab is tabbable.
    for(const [key,selected] of [['End',5],['ArrowRight',0],['ArrowLeft',5],['Home',0],['ArrowRight',1]]) {
      await p.keyboard.press(key);
      const target=p.getByRole('tab',exact(tabs[selected]));
      await focused(p,target);
      assert.equal(await target.getAttribute('aria-selected'),'true');
      assert.deepEqual(await p.getByRole('tab').evaluateAll(ns => ns.map(n=>n.tabIndex)),
        tabs.map((_,j)=> j===selected ? 0 : -1));
    }

    await button(p,'登记条目').click();
    await dialog.getByLabel('名称（必填）').fill('合成采集模块');
    await dialog.getByLabel('数量').fill('2');
    await dialog.getByLabel('单价').fill('123.45');
    await save();
    await dialog.waitFor({state:'hidden'});
    await text(p,'合成采集模块').waitFor();
    const equipment=await ledger(p,'设备与服务');
    const numerical=equipment.locator('tbody td').filter({hasText:/^(2|123\.45)$/});
    const amounts=await numerical.evaluateAll(ns=>ns.map(n=>[n.textContent.trim(),getComputedStyle(n).textAlign]));
    assert(amounts.some(([content])=>content==='2'));
    assert(amounts.some(([content])=>content.includes('123.45')));
    assert(amounts.every(([,a])=>a==='right'||a==='end'),'numeric ledger cells must align to the right');
    const editEquipment=button(equipment,'编辑');
    await editEquipment.focus();
    await p.keyboard.press('Enter');
    await dialog.waitFor();
    await close();
    await focused(p,editEquipment);

    await chooseTab(p,'待办');
    await p.getByText(/暂无待办/).waitFor();
    await button(p,'新建待办').click();
    await dialog.getByLabel('待办标题（必填）').fill('演示交付核对');
    await save();
    await dialog.waitFor({state:'hidden'});
    await text(p,'演示交付核对').waitFor();
    await focused(p,button(p,'新建待办'));
    await button(p,'标为完成').click();
    await text(p,'待办已完成。').waitFor();
    const taskLedger=await ledger(p,'待办');
    assert(await button(taskLedger,'重新打开').isVisible());

    const materialPath = '**/api/projects/*/materials?*';
    const fail = r => r.abort('failed');
    await p.route(materialPath,fail);
    await chooseTab(p,'项目材料');
    await button(p,'重试').waitFor();
    await p.unroute(materialPath,fail);
    await button(p,'重试').click();
    await p.getByText(/暂无项目材料/).waitFor();
    await button(p,'上传材料').click();
    await dialog.locator('input[type=file]').setInputFiles({
      name:'合成材料.txt',mimeType:'text/plain',buffer:Buffer.from('offline fixture'),
    });
    await dialog.getByLabel('材料类别').fill('演示分类');
    await button(dialog,'上传').click();
    await text(p,'材料已保存。').waitFor();
    await text(p,'合成材料.txt').waitFor();
    await focused(p,button(p,'上传材料'));
    await p.getByRole('tabpanel').getByLabel('搜索材料',{exact:true}).fill('不会存在的词');
    await p.getByText(/没有符合条件的材料/).waitFor();
    await p.getByRole('tabpanel').getByLabel('搜索材料',{exact:true}).fill('');
    await text(p,'合成材料.txt').waitFor();
    const materialLedger=await ledger(p,'项目材料');
    assert(await materialLedger.getByRole('link',exact('下载')).isVisible());

    await chooseTab(p,'模板与绑定');
    await p.getByText(/上传模板后即可识别标记/).waitFor();
    const archived = [];
    for(const [kind,sample,postfix] of [
      ['docx','下载 Word 示例','word'], ['xlsx','下载 Excel 示例','sheet'],
    ]) {
      await chooseTab(p,'模板与绑定');
      const dl=p.waitForEvent('download');
      await p.getByRole('link', exact(sample)).click();
      const file=path.join(tmp,'template-'+postfix+'.'+kind);
      await (await dl).saveAs(file);
      await button(p,'上传模板').click();
      await dialog.locator('input[type=file]').setInputFiles(file);
      await button(dialog,'上传并识别').click();
      await text(p,'模板已存入本机库。').waitFor();
      await p.getByRole('dialog').waitFor({state:'hidden'});
      const row = name => p.locator('.binding,[data-binding-row]').filter({ has:text(p,'{{'+name+'}}') });
      await pick(p,row('手写备注'),'绑定方式','留空手写');
      await pick(p,row('授权签名'),'绑定方式','PNG 签名图片');
      if(kind==='docx') {
        await pick(p,row('设备明细'),'来源分组','设备明细');
        await row('设备明细').getByLabel('条目序号').fill('1');
      }
      await button(p,'保存绑定').click();
      await text(p,'模板绑定已保存。').waitFor();
      await chooseTab(p,'直出与归档');
      const templateList = p.getByTestId('output-template-list');
      const templateName = path.basename(file);
      const templateRow = templateList.getByRole('row').filter({ has: text(p,templateName) });
      await text(templateRow,kind==='docx'?'Word · DOCX':'Excel · XLSX').waitFor();
      assert.equal(await p.locator('.office-generate').count(),0,'no persistent generation form');
      assert.equal(await p.getByRole('dialog').count(),0,'normal row actions require no dialog');
      const make = button(templateRow,'生成');
      const sign = button(templateRow,'带签名生成');
      const archiveSearch=p.getByRole('tabpanel').getByLabel('搜索成品',{exact:true});
      await archiveSearch.fill('不匹配本次成品的筛选');
      await text(p,'没有符合条件的成品。').waitFor();
      await sign.focus();
      await p.keyboard.press('Enter');
      const signingDialog=p.getByRole('dialog',exact('带签名生成'));
      await signingDialog.waitFor();
      const fileInput=signingDialog.locator('input[type=file]');
      const confirm=signingDialog.getByRole('checkbox');
      const blankWarning = text(signingDialog,'以下签名位置将留空：授权签名');
      await blankWarning.waitFor();
      await fileInput.setInputFiles({ name:'synthetic-pixel.png',mimeType:'image/png',buffer:PNG });
      await blankWarning.waitFor({state:'hidden'});
      await button(signingDialog,'生成并归档').click();
      await text(signingDialog,'请确认你有权使用选中的签名图片。').waitFor();
      await confirm.check();
      await fileInput.setInputFiles({ name:'replacement-synthetic-pixel.png',mimeType:'image/png',buffer:REPLACEMENT_PNG });
      assert.equal(await confirm.isChecked(),false,'authorization must not carry to a replacement file');
      await button(signingDialog,'生成并归档').click();
      await text(signingDialog,'请确认你有权使用选中的签名图片。').waitFor();
      await confirm.check();
      const blockArchive='**/api/projects/*/outputs?*';
      const failArchive=route=>route.abort('failed');
      await p.route(blockArchive,failArchive);
      const generation=p.waitForResponse(response=>response.request().method()==='POST' && response.url().endsWith('/generate'));
      await button(signingDialog,'生成并归档').click();
      const {output: generated}=await (await generation).json();
      await signingDialog.waitFor({state:'hidden'});
      const directDownload=p.locator('[data-testid=direct-output] a[href="/api/outputs/'+generated.id+'/download"]');
      await directDownload.waitFor();
      await text(p.getByTestId('direct-output'),generated.name).waitFor();
      await text(p,'未能读取生成记录').waitFor();
      assert.equal(await archiveSearch.inputValue(),'不匹配本次成品的筛选');
      const dlDirect=p.waitForEvent('download');
      await directDownload.click();
      const newFile=await dlDirect;
      assert.equal(newFile.suggestedFilename(),generated.name);
      assert.equal((await fs.readFile(await newFile.path())).subarray(0,2).toString(),'PK');
      await p.unroute(blockArchive,failArchive);
      await archiveSearch.fill('');
      await p.getByRole('link',exact('下载成品')).first().waitFor();

      // A normal row generates immediately, without opening any signature UI.
      // It cannot carry the file or confirmation from the previous signed render.
      const ordinaryResponse=p.waitForResponse(response=>response.request().method()==='POST' && response.url().endsWith('/generate'));
      await make.focus();
      await p.keyboard.press('Enter');
      const ordinary=await ordinaryResponse;
      assert(ordinary.ok());
      const payload=ordinary.request().postDataJSON();
      assert.deepEqual(payload.signatures||{},{});
      assert.notEqual(payload.signature_confirmed,true);
      assert.equal(await p.getByRole('dialog').count(),0,'direct generation must not open a dialog');
      const {output:unsigned}=await ordinary.json();
      assert.equal(unsigned.kind,kind);
      await p.locator('[data-testid=direct-output] a[href="/api/outputs/'+unsigned.id+'/download"]').waitFor();
      const records=p.getByRole('link', exact('下载成品'));
      await p.waitForFunction(expected=>Array.from(document.querySelectorAll('a[href$="/download"]'))
        .filter(x=>x.textContent==='下载成品').length===expected, archived.length+2);
      const [one,two]=await Promise.all([records.nth(0).getAttribute('href'),records.nth(1).getAttribute('href')]);
      assert.notEqual(one,two);
      const outputs=[];
      for(const href of [one,two]){
        const out=await fetch(base+href);
        assert(out.ok);
        const bytes=Buffer.from(await out.arrayBuffer());
        assert.equal(bytes.subarray(0,2).toString(),'PK');
        outputs.push(bytes);
      }
      assert(!outputs[0].equals(outputs[1]),'approved image and later blank archived output differ');
      const hasMedia=b=>b.includes(Buffer.from((kind==='docx'?'word':'xl')+'/media/'));
      assert.equal(hasMedia(outputs[0]),false,'later generation cannot reuse a previous PNG');
      assert.equal(hasMedia(outputs[1]),true,'confirmed synthetic PNG must be embedded');
      for(let i=0;i<archived.length;i++) {
        const r=await fetch(base+archived[i][0]);
        assert.deepEqual(Buffer.from(await r.arrayBuffer()),archived[i][1]);
      }
      archived.push([one,outputs[0]],[two,outputs[1]]);
    }
    const outputLedger=await ledger(p,'直出与归档');
    const summary=outputLedger.locator('summary').first();
    await summary.focus();
    await p.keyboard.press('Enter');
    assert.equal(await summary.locator('..').evaluate(n=>n.open),true,'output receipt digest keyboard toggle');
    await p.keyboard.press('Enter');
    assert.equal(await summary.locator('..').evaluate(n=>n.open),false);

    // A large viewport and pocket-width can browse the same persisted project.
    for(const width of [390,320]) {
      await p.setViewportSize({width,height:844});
      for(const name of tabs) {
        await chooseTab(p,name);
        if(ledgers[name]) {
          const table=await ledger(p,name);
          const action=table.locator('tbody :is(button,a)').first();
          await action.focus();
          await focused(p,action);
          assert(await action.evaluate(n=>{
            const r=n.getBoundingClientRect();
            return r.width>0 && r.left>=-.5 && r.right<=innerWidth+.5;
          }), 'narrow ledger actions must fit horizontally when focused: '+name);
          await widthFits(p);
        }
      }
      const nav = p.getByRole('tablist');
      assert(await nav.evaluate(node =>
        node.scrollWidth <= node.clientWidth &&
        [...node.querySelectorAll('[role=tab]')].every(tab => {
          const a=node.getBoundingClientRect(), b=tab.getBoundingClientRect();
          return b.width>0 && b.left>=a.left-.5 && b.right<=a.right+.5;
        })), 'all tabs must fit the narrow layout without lateral scroll');
      await chooseTab(p,'基础信息');
      await button(p,'编辑基础信息').click();
      await dialog.waitFor();
      await widthFits(p);
      const bounds=await dialog.boundingBox();
      assert(bounds && bounds.x>=0 && bounds.x+bounds.width<=width+.5);
      const fields=dialog.locator('.ant-modal-body');
      assert(await fields.evaluate(n=>n.scrollHeight>n.clientHeight), 'long mobile form must scroll');
      await fields.evaluate(n=>{n.scrollTop=n.scrollHeight;});
      await button(dialog,'保存').waitFor();
      assert(await button(dialog,'保存').evaluate(n=>{
        const box=n.getBoundingClientRect();return box.top>=0 && box.bottom<=innerHeight+.5;
      }), 'mobile dialog must keep its save button in the viewport');
      await close();
      await focused(p,button(p,'编辑基础信息'));
    }

    // Confirm each destructive action locally, protecting the exact row and archive.
    await p.setViewportSize({width:1440,height:980});
    await chooseTab(p,'设备与服务');
    await button(p,'登记条目').click();
    await dialog.getByLabel('名称（必填）').fill('保留合成服务');
    await save();
    await dialog.waitFor({state:'hidden'});
    await text(p,'保留合成服务').waitFor();

    const cases=[
      {tab:'设备与服务',title:'移除设备或服务',row:'合成采集模块',width:1440,
       match:r=>r.method()==='PUT' && /^\/api\/projects\/[^/]+$/.test(new URL(r.url()).pathname),
       success:'条目已移除。',next:'保留合成服务'},
      {tab:'待办',title:'移除待办',row:'演示交付核对',width:390,
       match:r=>r.method()==='POST' && /^\/api\/projects\/[^/]+\/tasks\/[^/]+\/remove$/.test(new URL(r.url()).pathname),
       success:'待办已移除。'},
      {tab:'项目材料',title:'移除项目材料',row:'合成材料.txt',width:320,
       match:r=>r.method()==='POST' && /^\/api\/materials\/[^/]+\/remove$/.test(new URL(r.url()).pathname),
       success:'材料已移除。',transportFailure:true},
    ];
    for(const scenario of cases) {
      await p.setViewportSize({width:scenario.width,height:844});
      await chooseTab(p,scenario.tab);
      const table=await ledger(p,scenario.tab);
      const row=name=>table.getByRole('row').filter({has:text(p,name)});
      const remove=button(row(scenario.row),'移除');
      const confirmDialog=p.getByRole('dialog',exact(scenario.title));
      const cancel=button(confirmDialog,'取消');
      const confirm=button(confirmDialog,'确认移除');
      let attempts=0,forwarded=0;
      const monitor=async route=>{
        if(!scenario.match(route.request())) return route.fallback();
        attempts++;
        if(scenario.transportFailure && attempts===1) return route.abort('failed');
        forwarded++;
        return route.fallback();
      };
      await p.route('**/api/**',monitor);
      try {
        await remove.focus();
        await p.keyboard.press('Enter');
        await confirmDialog.waitFor();
        await text(confirmDialog,scenario.row).waitFor();
        await focused(p,cancel);
        await widthFits(p);
        const box=await confirmDialog.boundingBox();
        assert(box && box.x>=0 && box.x+box.width<=scenario.width+.5);
        await close();
        await focused(p,remove);
        assert.equal(attempts,0,'Escape must not submit a deletion');
        assert(await row(scenario.row).isVisible());

        await remove.click();
        await focused(p,cancel);
        await p.keyboard.press('Enter');
        await confirmDialog.waitFor({state:'hidden'});
        await focused(p,remove);
        assert.equal(attempts,0,'cancel is the default action, not confirm');

        await remove.click();
        await confirm.click();
        if(scenario.transportFailure) {
          const failure=confirmDialog.locator('.ledger-modal-error[role=alert]');
          await failure.waitFor();
          await focused(p,failure);
          assert.equal(attempts,1);
          assert.equal(forwarded,0,'blocked request must never reach the server');
          // DOM behind the modal is inert: inspect the row by text, not its role.
          assert.equal(await p.locator('#work-panel table tbody').getByText(scenario.row,{exact:true}).count(),1);
          assert(await confirm.isEnabled(),'deliberate retry must be possible');
          await confirm.click();
        }
        await confirmDialog.waitFor({state:'hidden'});
        await text(p,scenario.success).waitFor();
        await row(scenario.row).waitFor({state:'detached'});
        assert.equal(attempts,scenario.transportFailure?2:1);
        assert.equal(forwarded,1,'confirmed delete must send one request to the server');
        if(scenario.next) await focused(p,button(row(scenario.next),'移除'));
        else await focused(p,p.getByRole('tab',exact(scenario.tab)));
      } finally { await p.unroute('**/api/**',monitor); }
    }
    for(const [href,bytes] of archived) {
      const r=await fetch(base+href);
      assert(r.ok);
      assert.deepEqual(Buffer.from(await r.arrayBuffer()),bytes,'deletions must not change archived snapshots');
    }

    await verifyProjectSwitch(p,context,base);
    await verifyBatchGeneration(p,context,base);
    await verifyStartupAndLedger(p,context,base);

    assert.deepEqual(await p.evaluate(()=>globalThis.__promagaCspViolations),[], 'unexpected Content-Security-Policy violations');
    assert.deepEqual(errors,[], 'unexpected browser errors');
    assert.deepEqual(external,[], 'attempted network traffic outside loopback app');
    console.log('Promaga browser verified: real Ant Modal/Form/Select/Table and six tabs at 1440/390/320px, keyboard/focus, all three row delete confirmations and blocked-transport retry, input validation, empty/loading/retry, material, tasks, DOCX/XLSX per-row and across-page batch, separate consent, archive and uncertain receipts; modern startup, separate equipment/service amounts and project-owned photos.');
  } finally {
    if(browser) await browser.close();
    if(server && server.exitCode===null && server.signalCode===null) {
      const exit=once(server,'exit');server.kill();await exit;
    }
    await fs.rm(tmp,{recursive:true,force:true});
  }
}
main().catch(error=>{ console.error(error);process.exitCode=1; });
