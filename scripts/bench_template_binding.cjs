/* Optional developer benchmark; the Promaga runtime does not depend on Node or Playwright. */
'use strict';
const {mkdtempSync, rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {resolve,join}=require('node:path');
const {spawn,spawnSync}=require('node:child_process');
const {once}=require('node:events');
const {equal:assertEqual}=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || '../web/node_modules/playwright');
const root=resolve(process.argv[2] || join(__dirname,'..'));
const python=process.env.PYTHON || 'python';
const expected=Number(process.env.MAX_BINDING_OPTIONS || '0');
const rounds=6, count=36, items=120, pageSize=12;
const temp=mkdtempSync(join(tmpdir(),'promaga-binding-bench-'));
const env={...process.env,PYTHONDONTWRITEBYTECODE:'1',PROMAGA_BENCH_DIR:temp};
let service,browser;
const seed=String.raw`
from base64 import b64encode
from pathlib import Path
import os
from promaga import catalog
from promaga.samples import _head, package, W
from promaga.server import Service
p=Path(os.environ["PROMAGA_BENCH_DIR"])/"promaga.sqlite3"
catalog.initialize(p)
s=Service(p)
s.request("POST","/api/projects",{"name":"合成模板测试工程","code":"SYN-1","items":[
 {"type":"equipment" if i%2==0 else "service","name":f"合成组件 {i+1}","quantity":"2","unit":"件","unit_price":"9.99"}
 for i in range(120)]})
main="word/document.xml"
body="".join("<w:p><w:r><w:t>{{Field"+str(n)+"}}</w:t></w:r></w:p>" for n in range(36))
parts=_head(main);parts[main]=f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'
t=s.request("POST","/api/templates",{"name":"合成密集表.docx","data":b64encode(package(parts)).decode()})["template"]
s.request("PUT","/api/templates/"+t["id"]+"/bindings",{"bindings":{m["key"]:{"kind":"field","source":f"items.{i+1}.name"} for i,m in enumerate(t["markers"])}})
`;
async function run(){
 const setup=spawnSync(python,['-c',seed],{cwd:root,env,encoding:'utf8'});
 if(setup.status!==0)throw Error(setup.stderr || String(setup.error));
 service=spawn(python,['-m','promaga','--host','127.0.0.1','--port','0','--data',temp],{cwd:root,env});
 const url=await new Promise((yes,no)=>{
  let output='';
  const clock=setTimeout(()=>no(Error('Local test server did not start.')),8000);
  const finish=(fn,value)=>{clearTimeout(clock);fn(value);};
  service.once('error',e=>finish(no,e));
  service.once('exit',()=>finish(no,Error('Local test server exited.')));
  service.stdout.on('data',chunk=>{
   output+=chunk;const match=output.match(/http:\/\/127\.0\.0\.1:\d+/);
   if(match)finish(yes,match[0]);
  });
 });
 browser=await chromium.launch(process.env.PROMAGA_CHROMIUM?{executablePath:process.env.PROMAGA_CHROMIUM}:{});
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 const errors=[],outside=[];
 page.on('pageerror',error=>errors.push(String(error)));
 page.on('request',request=>{if(!request.url().startsWith(url+'/'))outside.push(request.url());});
 await page.goto(url);
 await page.getByRole('tab',{name:'模板与绑定'}).waitFor();
 const selectTab=async name=>page.getByRole('tab',{name,exact:true}).click();
 const pnl=page.locator('#work-panel');
 const ant=Boolean(await page.locator('meta[name="promaga-ui"]').count());
 const samples=[];
 for(let i=0;i<rounds;i++){
  await selectTab('基础信息');
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const start=await page.evaluate(()=>performance.now());
  await selectTab('模板与绑定');
  await pnl.locator('.binding').nth((ant?pageSize:count)-1).waitFor();
  const mounted=await page.evaluate(x=>performance.now()-x,start);
  const state=await pnl.evaluate(async (panel, start)=>{
   await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
   return { ready_and_two_frames_ms:Math.round((performance.now()-start)*10)/10,
    markers:panel.querySelectorAll('.binding').length,
    native_options:panel.querySelectorAll('.binding select option').length,
    ant_selects:panel.querySelectorAll('.binding .ant-select').length};
  },start);
  samples.push({click_to_ready_ms:Math.round(mounted*10)/10,...state});
 }
 let visible_field_options=null;
 if(ant){
  const row=pnl.locator('.binding').first();
  const combo=row.getByRole('combobox',{name:'读取字段',exact:true});
  await combo.focus();
  await combo.press('ArrowDown');
  const choices=page.locator('.ant-select-dropdown:visible .ant-select-item-option');
  await choices.nth(7).waitFor();
  visible_field_options=await choices.count();
  if(visible_field_options!==8||samples.some(x=>x.ant_selects!==pageSize*3||x.native_options!==0))
   throw Error('Indexed Ant binding should have three compact selects per visible marker and eight fields, without pre-expanding item choices.');
  await page.keyboard.press('Escape');
  const first=await row.locator('code').textContent();
  const index=()=>pnl.locator('.binding').first().getByRole('spinbutton',{name:'条目序号',exact:true});
  await index().fill('7');
  await index().press('Tab');
  await pnl.locator('.ant-pagination-item-3').click();
  const last=await row.locator('code').textContent();
  if(first===last||await pnl.locator('.binding').count()!==pageSize)throw Error('Binding pager did not change its active markers.');
  await index().fill('200');
  await index().press('Tab');
  await pnl.locator('.ant-pagination-item-1').click();
  assertEqual(await index().inputValue(),'7','cross-page draft should persist');
  const saved=page.waitForResponse(r=>r.ok()&&r.request().method()==='PUT'&&r.url().endsWith('/bindings'));
  await page.getByRole('button',{name:'保存绑定',exact:true}).click();
  const data=await (await saved).json();
  const key=t=>t.trim().slice(2,-2);
  assertEqual(Object.keys(data.template.bindings).length,count,'all bindings remain present');
  assertEqual(data.template.bindings[key(first)].source,'items.7.name','first-page edit is saved');
  assertEqual(data.template.bindings[key(last)].source,'items.200.name','last-page edit is saved');
 }
 console.log(JSON.stringify({chromium:browser.version(),items,expected_markers:count,visible_field_options,samples},null,2));
 if(errors.length||outside.length)throw Error(JSON.stringify({errors,outside}));
 if(samples.some(x=>x.markers!==(ant?pageSize:count)||expected>0&&x.native_options>expected))
  throw Error('Binding fixture mismatch or too many native options.');
}
run().catch(error=>{console.error(error);process.exitCode=1;}).finally(async()=>{
 if(browser)await browser.close();
 if(service&&service.exitCode===null&&service.signalCode===null){
  const exited=once(service,'close');service.kill();await exited;
 }
 rmSync(temp,{recursive:true,force:true});
});
