'use strict';
// Optional browser check; runtime has no Playwright dependency.
// PROMAGA_SOURCE=. PROMAGA_BROWSERS_MODULE=playwright node scripts/verify_workbench_ui.cjs
const assert = require('node:assert/strict');
const { once } = require('node:events');
const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require(process.env.PROMAGA_BROWSERS_MODULE || 'playwright');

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
function button(p, name) { return p.getByRole('button', exact(name)); }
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
  const table=panel.getByRole('table',exact(ledgers[name]));
  await table.waitFor();
  assert(await table.evaluate(n=>n instanceof HTMLTableElement),'ledger must be a native table');
  const headers=table.locator(':scope > thead th[scope=col]');
  assert((await headers.count())>=3,'ledger must label its columns');
  const rows=table.locator(':scope > tbody > tr');
  assert((await rows.count())>0,'test ledger must contain actual sample records');
  assert(await rows.evaluateAll(rs=>rs.every(r=>r.querySelector('th[scope=row]') &&
    getComputedStyle(r).boxShadow==='none')),'name each row and do not visually turn rows back into floating cards');
  assert.equal(await panel.locator('article.record').count(),0,'entry cards cannot replace ledger table rows');
  return table;
}
async function settleProject(p, heading) {
  await p.getByRole('heading', exact(heading)).waitFor();
}
async function chooseTab(p, name) {
  const tab = p.getByRole('tab', exact(name));
  await tab.click();
  assert.equal(await tab.getAttribute('aria-selected'), 'true');
  await p.getByRole('tabpanel').waitFor();
  await p.waitForFunction(() => !document.querySelector('#work-panel [aria-busy=true]'));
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
    let entered;
    const reached = new Promise(r => { entered=r; });
    const listRoute='**/api/projects?*';
    const delay=async r => { entered(); await hold; await r.fallback(); };
    await p.route(listRoute,delay);
    await p.goto(base+'/',{waitUntil:'domcontentloaded'});
    await reached;
    await p.locator('#view[aria-busy=true]').waitFor();
    resume();
    await text(p,'这里还没有项目。').waitFor();
    await p.unroute(listRoute,delay);

    const create = button(p,'创建项目');
    const dialog=p.locator('dialog');
    const close=async () => { await p.keyboard.press('Escape'); await dialog.waitFor({state:'hidden'}); };
    const save=async () => { await button(dialog,'保存').click(); };
    await create.click();
    await dialog.waitFor();
    await focused(p,dialog.getByLabel('项目名称（必填）'));
    await close();
    await focused(p,create);
    await create.click();
    await dialog.getByLabel('项目名称（必填）').fill('合成项目 · 交付工作台');
    await save();
    await p.locator('#dialog-error').waitFor();
    await dialog.getByLabel('项目编号').fill('UX-DEMO');
    await dialog.getByLabel('甲方',{exact:true}).fill('演示甲方');
    await dialog.getByLabel('乙方',{exact:true}).fill('演示乙方');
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
    await focused(p,p.getByRole('tab',exact('设备与服务')));
    const equipment=await ledger(p,'设备与服务');
    const numerical=equipment.locator('tbody .ledger-num .ledger-cell');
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
    await p.getByRole('searchbox',exact('搜索材料')).fill('不会存在的词');
    await p.getByText(/没有符合条件的材料/).waitFor();
    await p.getByRole('searchbox',exact('搜索材料')).fill('');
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
      const row = name => p.locator('.binding').filter({ has:text(p,'{{'+name+'}}') });
      await row('手写备注').getByLabel('绑定方式').selectOption('blank');
      await row('授权签名').getByLabel('绑定方式').selectOption('signature');
      if(kind==='docx') {
        await row('设备明细').getByLabel('来源分组').selectOption('equipment');
        await row('设备明细').getByLabel('条目序号').fill('1');
      }
      await button(p,'保存绑定').click();
      await text(p,'模板绑定已保存。').waitFor();
      await chooseTab(p,'直出与归档');
      const fileInput=p.locator('input[type=file][name^="png-"]');
      const confirm=p.locator('[name=signature_confirmed]');
      await fileInput.setInputFiles({ name:'synthetic-pixel.png',mimeType:'image/png',buffer:PNG });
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
      const fields=dialog.locator('#dialog-fields');
      assert(await fields.evaluate(n=>n.scrollHeight>n.clientHeight), 'long mobile form must scroll');
      await fields.evaluate(n=>{n.scrollTop=n.scrollHeight;});
      await button(dialog,'保存').waitFor();
      assert(await button(dialog,'保存').evaluate(n=>{
        const box=n.getBoundingClientRect();return box.top>=0 && box.bottom<=innerHeight+.5;
      }), 'mobile dialog must keep its save button in the viewport');
      await close();
      await focused(p,button(p,'编辑基础信息'));
    }

    assert.deepEqual(errors,[], 'unexpected browser errors');
    assert.deepEqual(external,[], 'attempted network traffic outside loopback app');
    console.log('Promaga browser verified: 6 tabs and 4 semantic ledgers at 1440/390/320px, keyboard/focus, input validation, empty/loading/retry, material, tasks, DOCX/XLSX consent and archive.');
  } finally {
    if(browser) await browser.close();
    if(server && server.exitCode===null && server.signalCode===null) {
      const exit=once(server,'exit');server.kill();await exit;
    }
    await fs.rm(tmp,{recursive:true,force:true});
  }
}
main().catch(error=>{ console.error(error);process.exitCode=1; });
