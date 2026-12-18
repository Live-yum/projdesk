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
  const ant=panel.locator('.ant-table');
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
  const field=scope.getByRole('combobox',exact(label));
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
    await dialog.locator('#project-edit-code').fill('UX-DEMO');
    await dialog.locator('#project-edit-party_a').fill('演示甲方');
    await dialog.locator('#project-edit-party_b').fill('演示乙方');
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
      const fileInput=p.getByRole('tabpanel').locator('input[type=file]');
      const confirm=p.getByRole('tabpanel').getByRole('checkbox');
      const blankWarning = text(p,'以下签名位置将留空：授权签名');
      await blankWarning.waitFor();
      await fileInput.setInputFiles({ name:'synthetic-pixel.png',mimeType:'image/png',buffer:PNG });
      await blankWarning.waitFor({state:'hidden'});
      await button(p,'生成并归档').click();
      await text(p,'请确认你有权使用选中的签名图片。').waitFor();
      await confirm.check();
      await button(p,'生成并归档').click();
      await p.getByText(/文件已生成并归档：/).waitFor();
      assert.equal(await fileInput.inputValue(),'');
      assert.equal(await confirm.isChecked(),false);
      // Generate again without explicit PNG: resulting Word/Excel must have no image.
      await p.getByRole('button', exact('生成并归档')).click();
      const records=p.getByRole('link', exact('下载成品'));
      await p.waitForFunction(expected=>Array.from(document.querySelectorAll('a[href$="/download"]'))
        .filter(x=>x.textContent==='下载成品').length===expected, archived.length+2);
      const target = records.first();
      await focused(p,target);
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

    assert.deepEqual(await p.evaluate(()=>globalThis.__promagaCspViolations),[], 'unexpected Content-Security-Policy violations');
    assert.deepEqual(errors,[], 'unexpected browser errors');
    assert.deepEqual(external,[], 'attempted network traffic outside loopback app');
    console.log('Promaga browser verified: real Ant Modal/Form/Select/Table and six tabs at 1440/390/320px, keyboard/focus, all three row delete confirmations and blocked-transport retry, input validation, empty/loading/retry, material, tasks, DOCX/XLSX consent and archive.');
  } finally {
    if(browser) await browser.close();
    if(server && server.exitCode===null && server.signalCode===null) {
      const exit=once(server,'exit');server.kill();await exit;
    }
    await fs.rm(tmp,{recursive:true,force:true});
  }
}
main().catch(error=>{ console.error(error);process.exitCode=1; });
