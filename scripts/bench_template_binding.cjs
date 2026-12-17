/* Optional developer benchmark; the Promaga runtime does not depend on Node or Playwright. */
'use strict';
const {mkdtempSync, rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {resolve,join}=require('node:path');
const {spawn,spawnSync}=require('node:child_process');
const {once}=require('node:events');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root=resolve(process.argv[2] || join(__dirname,'..'));
const python=process.env.PYTHON || 'python';
const expected=Number(process.env.MAX_BINDING_OPTIONS || '0');
const rounds=6, count=36, items=120;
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
 const samples=await page.evaluate(async rounds=>{
  const paint=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  const result=[];
  for(let i=0;i<rounds;i++){
   document.getElementById('tab-project').click();
   await paint();
   const start=performance.now();
   document.getElementById('tab-templates').click();
   const mount=performance.now()-start;
   await paint();
   const panel=document.getElementById('work-panel');
   result.push({mount_ms:Math.round(mount*10)/10,paint_ms:Math.round((performance.now()-start)*10)/10,
    markers:panel.querySelectorAll('.binding').length,options:panel.querySelectorAll('.binding select option').length});
  }
  return result;
 },rounds);
 console.log(JSON.stringify({chromium:browser.version(),items,expected_markers:count,samples},null,2));
 if(errors.length||outside.length)throw Error(JSON.stringify({errors,outside}));
 if(samples.some(x=>x.markers!==count||expected>0&&x.options>expected))
  throw Error('Binding fixture mismatch or too many native options.');
}
run().catch(error=>{console.error(error);process.exitCode=1;}).finally(async()=>{
 if(browser)await browser.close();
 if(service&&service.exitCode===null&&service.signalCode===null){
  const exited=once(service,'close');service.kill();await exited;
 }
 rmSync(temp,{recursive:true,force:true});
});
