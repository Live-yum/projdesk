'use strict';

const $=id=>document.getElementById(id);
const s={templates:[],detail:null,templateId:'',tab:'project',seq:0};
const PAGE_SIZE=20;
let activeCollection=null;
let detailRequest;
const scopedFilters=new Map();
const baseFields=[['name','项目名称'],['code','项目编号'],['status','状态'],['party_a','甲方'],['party_b','乙方'],['customer','客户 / 联系单位'],['order_no','订单号'],['date','项目日期'],['amount','项目金额'],['notes','备注']];
const statusLabels={planning:'筹备中',active:'进行中',done:'已完成',on_hold:'暂停'};
const parties={party_a:'甲方',party_b:'乙方',internal:'内部'};
const itemType={equipment:'设备',service:'服务'};
const tabLabels={project:'基础信息',items:'设备与服务',tasks:'待办',materials:'项目材料',templates:'模板与绑定',outputs:'直出与归档'};
function el(tag, attrs={}, ...children){
  const node=document.createElement(tag);
  for(const [key,value] of Object.entries(attrs)){
    if(value===null||value===undefined)continue;
    if(key==='cls')node.className=value;
    else if(key==='on')for(const [event,fn] of Object.entries(value))node.addEventListener(event,fn);
    else if(key==='value')node.value=value;
    else if(key==='checked')node.checked=value;
    else if(value===true)node.setAttribute(key,'');
    else if(value!==false)node.setAttribute(key,value);
  }
  for(const child of children.flat(Infinity))if(child!==null&&child!==undefined)node.append(child);
  return node;
}
const b=(caption,fn,cls='')=>el('button',{type:'button',cls,on:{click:fn}},caption);
const link=(caption,href)=>el('a',{cls:'button',href},caption);
const section=(...content)=>el('section',{cls:'panel'},content);
const empty=t=>el('p',{cls:'empty'},t);
const note=t=>el('p',{cls:'help'},t);
function select(name,options,value){
 const node=el('select',{name});
 for(const [v,label] of options)node.append(el('option',{value:v},label));
 if(value!==undefined)node.value=value;
 return node;
}
const field=(label,control,extra='',wide=false)=>{
 if(!control.hasAttribute('aria-label')&&!control.hasAttribute('aria-labelledby'))control.setAttribute('aria-label',label);
 return el('label',{cls:'field'+(wide?' wide':'')},el('span',{},label),control,extra&&el('small',{},extra));
};
const input=(name,value='',attrs={})=>el('input',{name,value,maxlength:160,...attrs});
const area=(name,value='')=>el('textarea',{name,maxlength:2000},value);
const kindTitle=k=>k==='docx'?'Word · DOCX':'Excel · XLSX';
const idPath=id=>encodeURIComponent(id);
function flash(message,error=false){
 const out=$('flash');out.hidden=!message;out.className=error?'error':'';out.textContent=message||'';
}
async function api(path,data,method='POST',signal){
 const response=await fetch(path,data===undefined?{signal}:{signal,method,headers:{'Content-Type':'application/json','X-Promaga':'1'},body:JSON.stringify(data)});
 const json=await response.json().catch(()=>null);
 if(!response.ok||!json)throw Error(json?.error||'读取失败，请确认本机服务正在运行。');
 return json;
}
async function busy(button, job){
 if(button)button.disabled=true;
 try{await job();}catch(e){flash(e.message,true);}finally{if(button?.isConnected)button.disabled=false;}
}
function resetFocus(){document.querySelector('[role=tab][aria-selected=true]')?.focus();}
function dateLabel(value){const date=new Date(value);return value&&Number.isFinite(date.getTime())?date.toLocaleString('zh-CN'):value||'—';}
function browserDate(d=new Date()){
 const part=n=>String(n).padStart(2,'0');
 return [d.getFullYear(),part(d.getMonth()+1),part(d.getDate())].join('-');
}
function updateProjectHighlight(){
 for(const node of $('projects').querySelectorAll('button[data-project]'))
  node.setAttribute('aria-current',String(node.dataset.project===s.detail?.id));
}
function mountCollection({list,pager,key,endpoint,controls,draw,emptyText,options={},extra=()=>({}),placeholder=empty}){
 const status=el('p',{cls:'collection-status',role:'status',tabindex:-1});
 const previous=b('上一页',()=>request(options.page-1,true),'small');
 const next=b('下一页',()=>request(options.page+1,true),'small');
 const retry=b('重试',()=>request(options.page||1,false),'small');
 previous.disabled=next.disabled=true;retry.hidden=true;pager.append(status,previous,next,retry);
 let timer=0, controller, generation=0;
 const allowed=()=>list.isConnected;
 function cancel(){
  clearTimeout(timer);timer=0;controller?.abort();generation++;
 }
 function loading(){
  list.setAttribute('aria-busy','true');
  previous.disabled=next.disabled=true;retry.hidden=true;
  status.textContent='正在读取…';
 }
 async function request(page=options.page||1,focus=false){
  if(!allowed())return;
  cancel();const stamp=generation;
  const abort=new AbortController();controller=abort;
  loading();
  options.page=page;
  const params=new URLSearchParams({page:String(page),page_size:String(PAGE_SIZE),...extra()});
  for(const [name,control] of Object.entries(controls)){
   options[name]=control.value.trim();
   if(options[name])params.set(name,options[name]);
  }
  try{
   const data=await api(endpoint+'?'+params,undefined,'GET',abort.signal);
   if(!allowed()||stamp!==generation)return;
   const rows=data[key],total=data.total,size=data.page_size;
   if(!Array.isArray(rows)||!Number.isSafeInteger(total)||total<0||!Number.isSafeInteger(size)||size<1||
      !Number.isSafeInteger(data.page)||data.page<1)
    throw Error('列表响应无效，请重试。');
   const last=Math.max(1,Math.ceil(total/size));
   if(page>last)return request(last,focus);
   options.page=data.page;
   list.replaceChildren(...(rows.length?rows.map(draw):[placeholder(emptyText(options))]));
   status.textContent=total?'第 '+options.page+' / '+last+' 页 · 共 '+total+' 条':'共 0 条';
   previous.disabled=options.page<=1;next.disabled=options.page>=last;
   if(focus)status.focus({preventScroll:true});
  }catch(error){
   if(!allowed()||stamp!==generation||error.name==='AbortError')return;
   list.replaceChildren(placeholder('未能读取列表。'));
   status.textContent=error.message;retry.hidden=false;
  }finally{
   if(allowed()&&stamp===generation)list.setAttribute('aria-busy','false');
  }
 }
 for(const [name,control] of Object.entries(controls)){
  if(options[name]!==undefined)control.value=options[name];
  if(control.type==='search')control.addEventListener('input',()=>{
   options[name]=control.value.trim();
   options.page=1;
   cancel();list.replaceChildren();loading();
   timer=setTimeout(()=>request(1),200);
  });
  else control.addEventListener('change',()=>{list.replaceChildren();request(1);});
 }
 return {reload:request,cancel};
}
function projectRow(p){
 return el('button',{type:'button','data-project':p.id,'aria-current':String(p.id===s.detail?.id),on:{click:()=>loadProject(p.id)}},
    el('span',{cls:'project-name'},p.name),el('small',{},[p.code,statusLabels[p.status]].filter(Boolean).join(' · ')));
}
const sidebarOptions={page:1};
const projectList=mountCollection({list:$('projects'),pager:$('projects-page'),key:'projects',endpoint:'/api/projects',
 controls:{q:$('filter'),status:$('project-status')},options:sidebarOptions,
 emptyText:f=>f.q||f.status?'没有符合条件的项目。':'这里还没有项目。',
 draw:projectRow
});
async function loadProject(id,keepTab=false){
 const seq=++s.seq;$('view').setAttribute('aria-busy','true');flash('');
 detailRequest?.abort();
 const request=new AbortController();detailRequest=request;
 try{
  const {project}=await api('/api/projects/'+idPath(id),undefined,'GET',request.signal);if(seq!==s.seq)return;
  s.detail=project;if(!keepTab)s.tab='project';updateProjectHighlight();render();
 }catch(e){if(seq===s.seq&&e.name!=='AbortError')flash(e.message,true);}
 finally{if(seq===s.seq){$('view').setAttribute('aria-busy','false');detailRequest=undefined;}}
}
async function refreshList(){
 await projectList.reload();
}
const ledgerColumns={
 items:[['名称','name'],['类别','text'],['数量','num'],['单价','num'],['操作','actions']],
 tasks:[['待办事项','name'],['办理方','text'],['截止日期','date'],['状态','status'],['操作','actions']],
 materials:[['文件名','name'],['分类','text'],['归属','text'],['操作','actions']],
 outputs:[['成品文件','name'],['格式','text'],['生成时间','date'],['操作','actions']],
};
function makeLedger(key,title){
 const columns=ledgerColumns[key];
 const body=el('tbody',{role:'rowgroup'});
 const head=el('thead',{role:'rowgroup'},el('tr',{role:'row'},columns.map(([label,kind])=>
  el('th',{scope:'col',role:'columnheader',cls:'ledger-'+kind},label))));
 const table=el('table',{cls:'ledger-table ledger-'+key,role:'table','aria-label':title},head,body);
 const placeholder=message=>el('tr',{cls:'ledger-placeholder',role:'row'},
  el('td',{colspan:columns.length,role:'cell'},empty(message)));
 return {table,body,placeholder};
}
function ledgerRow(key,cells,extra=''){
 return el('tr',{cls:'record ledger-row'+(extra?' '+extra:''),role:'row'},ledgerColumns[key].map(([label,kind],i)=>
  el(i?'td':'th',{scope:i?undefined:'row',role:i?'cell':'rowheader',cls:'ledger-'+kind,'data-label':i&&kind!=='actions'?label:undefined},
   i&&kind!=='actions'?el('span',{cls:'mobile-cell-label','aria-hidden':'true'},label):null,
   el('div',{cls:'ledger-cell'},cells[i]??'—'))));
}
const ledgerSection=(...content)=>el('section',{cls:'panel ledger-view'},content);
const ledgerActions=(...content)=>el('div',{cls:'actions'},content);
function projectCollection(p,key,title,controls,draw,emptyText,extra){
 const name=p.id+'/'+key;
 const options=scopedFilters.get(name)||{page:1};
 scopedFilters.delete(name);scopedFilters.set(name,options);
 if(scopedFilters.size>36)scopedFilters.delete(scopedFilters.keys().next().value);
 const {table,body,placeholder}=makeLedger(key,title),pager=el('div',{cls:'collection-page'});
 const controller=mountCollection({list:body,pager,key,endpoint:'/api/projects/'+idPath(p.id)+'/'+key,
   options,controls,draw,emptyText,extra,placeholder});
 activeCollection=controller;
 queueMicrotask(()=>controller.reload());
 return {list:table,pager,reload:controller.reload};
}
async function refreshTemplates(){
 const {templates}=await api('/api/templates');s.templates=templates;
 if(!templates.some(t=>t.id===s.templateId))s.templateId=templates[0]?.id||'';
}
function render(){
 activeCollection?.cancel();activeCollection=null;
 const view=$('view');view.setAttribute('aria-busy','false');
 if(!s.detail){view.replaceChildren(el('section',{cls:'empty-stage'},
  el('h1',{},'项目资料与模板直出'),
  el('p',{},'每个项目集中保存设备、服务、待办和材料。用自己的 Word 或 Excel 模板生成归档文件。'),
  b('创建项目',()=>openProject(), 'primary')));return;}
 const p=s.detail;
 const bar=el('div',{cls:'tabs',role:'tablist','aria-label':'项目功能'});
 const keys=Object.keys(tabLabels);
 for(const [i,key] of keys.entries()){
  const tab=el('button',{type:'button',role:'tab',id:'tab-'+key,'aria-selected':String(key===s.tab),'aria-controls':'work-panel',
    tabindex:key===s.tab?0:-1,on:{click:()=>{s.tab=key;flash('');render();resetFocus();},keydown:e=>{
      const next=({ArrowLeft:(i+keys.length-1)%keys.length,ArrowRight:(i+1)%keys.length,Home:0,End:keys.length-1})[e.key];
      if(next===undefined)return;e.preventDefault();s.tab=keys[next];flash('');render();resetFocus();
    }}},tabLabels[key]);bar.append(tab);
 }
 view.replaceChildren(el('header',{cls:'project-heading'},
   el('h1',{},p.name),
   el('div',{cls:'project-meta'},p.code&&el('span',{cls:'project-code'},p.code),
     el('span',{cls:'project-state'},statusLabels[p.status]||p.status))),
  bar,
  el('div',{role:'tabpanel',id:'work-panel','aria-labelledby':'tab-'+s.tab,tabindex:0},
   ({project:showProject,items:showItems,tasks:showTasks,materials:showMaterials,templates:showTemplates,outputs:showOutputs})[s.tab](p)));
}
let dialogOwner=null;
const dlg=$('edit-dialog');
const form=$('dialog-form');
function openDialog(title,fields,job,submit='保存'){
 dialogOwner=document.activeElement;$('dialog-title').textContent=title;$('dialog-fields').replaceChildren(fields);
 const error=$('dialog-error');error.hidden=true;error.textContent='';$('dialog-save').textContent=submit;
 $('dialog-save').disabled=false;$('dialog-cancel').disabled=false;$('dialog-close').disabled=false;
 form.onsubmit=async e=>{
  e.preventDefault();error.hidden=true;
  $('dialog-save').disabled=$('dialog-cancel').disabled=$('dialog-close').disabled=true;
  try{const message=await job(new FormData(form));dlg.close();flash(message);}
  catch(err){error.textContent=err.message;error.hidden=false;}
  finally{$('dialog-save').disabled=$('dialog-cancel').disabled=$('dialog-close').disabled=false;}
 };
 dlg.showModal();$('dialog-fields').scrollTop=0;$('dialog-fields').querySelector('input,select,textarea')?.focus();
}
$('dialog-close').onclick=$('dialog-cancel').onclick=()=>dlg.close();
dlg.addEventListener('close',()=>{if(dialogOwner?.isConnected)dialogOwner.focus();else document.querySelector('[role=tab][aria-selected=true]')?.focus();});
dlg.addEventListener('cancel',e=>{if($('dialog-save').disabled)e.preventDefault();});
function projectPayload(p){return Object.fromEntries([...baseFields.map(([k])=>[k,p[k]??'']),['fields',p.fields||{}],['items',p.items||[]]]);}
function showProject(p){
 const details=baseFields.filter(([key])=>!['name','code','status','notes'].includes(key));
 const custom=Object.entries(p.fields||{});
 return [section(el('div',{cls:'toolbar'},el('h2',{},'项目档案'),b('编辑基础信息',()=>openProject(p),'primary')),
   el('dl',{cls:'definition-sheet'},details.map(([key,label])=>
     el('div',{cls:'definition-row'},el('dt',{},label),el('dd',{cls:key==='amount'||key==='date'?'numeric':null},p[key]||'—')))),
   el('div',{cls:'project-notes'},el('h3',{},'备注'),p.notes?el('p',{},p.notes):empty('尚无备注。'))),
 section(el('div',{cls:'toolbar'},el('h2',{},'自定义字段'),b('添加自定义字段',()=>openProject(p,true))),
   custom.length?el('dl',{cls:'definition-sheet'},custom.map(([key,value])=>
     el('div',{cls:'definition-row'},el('dt',{},el('code',{},'{{'+key+'}}')),el('dd',{},value||'—')))):
     empty('可以添加交付地点、保修期等字段，供模板绑定使用。'))];
}
function openProject(p,focusCustom=false){
 const draft=projectPayload(p||{status:'planning'}), custom=el('div',{cls:'stack wide'});
 const customRows=el('div',{cls:'stack'});
 function customRow(k='',v=''){
  const key=input('custom-key',k,{placeholder:'例如 交付地点',maxlength:64,required:true});
  const line=el('div',{cls:'record grid'},field('字段名',key),field('字段值',input('custom-value',v,{maxlength:2000})));
  line.append(el('div',{cls:'wide actions'},b('移除此字段',()=>{line.remove();})));
  customRows.append(line);return key;
 }
 custom.append(el('h3',{},'自定义字段'),note('可以使用中文字段名，例如「交付地点」。同名字段只保存一次。'),customRows,b('＋ 添加字段',()=>customRow().focus(),'small'));
 for(const [k,v] of Object.entries(draft.fields))customRow(k,v);
 const fields=el('div',{cls:'grid'},baseFields.map(([k,label])=>field(label+(k==='name'?'（必填）':''),
  k==='status'?select(k,Object.entries(statusLabels),draft[k]):k==='notes'?area(k,draft[k]):
  input(k,draft[k],k==='name'?{required:true}:k==='date'?{type:'date'}:k==='amount'?{inputmode:'decimal'}:{}),
  '',k==='notes')),custom);
 openDialog(p?'编辑项目档案':'新建项目',fields,async data=>{
  const values=Object.fromEntries(baseFields.map(([k])=>[k,String(data.get(k)||'').trim()]));
  const keys=data.getAll('custom-key').map(x=>String(x).trim()), vals=data.getAll('custom-value');
  if(keys.some(k=>!k)||new Set(keys).size!==keys.length)throw Error('自定义字段名不能为空或重复。');
  const body={...values,fields:Object.fromEntries(keys.map((k,i)=>[k,String(vals[i])])),items:draft.items};
  const {project}=await api(p?'/api/projects/'+idPath(p.id):'/api/projects',body,p?'PUT':'POST');
  await refreshList();await loadProject(project.id,Boolean(p));return p?'项目档案已更新。':'项目已创建。';
 });
 if(focusCustom)(customRows.querySelector('input')||customRow()).focus();
}
function showItems(p){
 const items=p.items||[];
 const title='设备与服务明细';
 const {table,body,placeholder}=makeLedger('items',title);
 body.append(...(items.length?items.map((item,i)=>ledgerRow('items',[
  [el('strong',{},item.name),item.spec?el('p',{cls:'ledger-meta'},item.spec):null,
   item.notes?el('p',{cls:'ledger-note'},item.notes):null],
  itemType[item.type]||item.type,
  [item.quantity,item.unit].filter(Boolean).join(' ')||'—',item.unit_price||'—',
  ledgerActions(b('编辑',()=>openItem(p,i),'small'),b('移除',e=>busy(e.currentTarget,async()=>{
   if(!window.confirm('从项目中移除此条目？已生成文件不受影响。'))return;
   await saveItems(p,items.filter((_,j)=>j!==i));flash('条目已移除。');
  }),'small danger')),
 ])):[placeholder('暂无设备或服务。')]));
 return ledgerSection(el('div',{cls:'toolbar'},el('h2',{},title),b('登记条目',()=>openItem(p),'primary')),table);
}
async function saveItems(p,items){
 await api('/api/projects/'+idPath(p.id),{...projectPayload(p),items},'PUT');
 await loadProject(p.id,true);
}
function openItem(p,i){
 const item=p.items?.[i]||{type:'equipment'};
 const keys=[['name','名称（必填）'],['spec','规格 / 服务范围'],['quantity','数量'],['unit','单位'],['unit_price','单价'],['notes','备注']];
 openDialog(i===undefined?'登记设备或服务':'编辑设备或服务',
  el('div',{cls:'grid'},field('类型',select('type',Object.entries(itemType),item.type)),keys.map(([k,label])=>
   field(label,k==='notes'?area(k,item[k]):input(k,item[k],{required:k==='name',inputmode:k==='quantity'||k==='unit_price'?'decimal':undefined}),'',k==='notes'))),
  async data=>{const items=[...(p.items||[])],row=Object.fromEntries([...data].map(([k,v])=>[k,String(v).trim()]));
   if(i===undefined)items.push(row);else items[i]=row;
   await saveItems(p,items);return '项目明细已保存。';});
}
function picked(formData,key,max){
 const file=formData.get(key);
 if(!(file instanceof File)||!file.size)throw Error('请选择一个非空文件。');
 if(file.size>max*1024*1024)throw Error('文件大于 '+max+' MiB，请选择较小的文件。');
 return file;
}
async function encode(file){
 return new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onload=()=>resolve(String(reader.result).split(',',2)[1]);
  reader.onerror=()=>reject(Error('无法读取所选文件。'));reader.readAsDataURL(file);
 });
}
function showMaterials(p){
 const title='项目材料';
 const q=input('material-search','',{type:'search',maxlength:120,placeholder:'文件名或分类'});
 const party=select('material-party',[['','全部归属'],...Object.entries(parties)]);
 const files=projectCollection(p,'materials',title,{q,party},m=>ledgerRow('materials',[
  el('strong',{},m.name),m.category||'—',parties[m.party]||'—',
  ledgerActions(link('下载','/api/materials/'+idPath(m.id)+'/download'),b('移除',e=>busy(e.currentTarget,async()=>{
   if(!window.confirm('移除此项目材料？'))return;
   await api('/api/materials/'+idPath(m.id)+'/remove',{});await files.reload();flash('材料已移除。');
  }),'small danger')),
 ]),f=>f.q||f.party?'没有符合条件的材料。':'暂无项目材料。');
 return ledgerSection(el('div',{cls:'toolbar'},el('h2',{},title),b('上传材料',()=>openMaterial(p,files.reload),'primary')),
  el('div',{cls:'collection-filters'},field('搜索材料',q),field('材料归属',party)),files.list,files.pager);
}
function openMaterial(p,reload){
 openDialog('上传项目材料',el('div',{cls:'grid'},
  field('材料文件（必填）',input('file','',{type:'file',required:true}),'每份最多 12 MiB。',true),
  field('材料类别',input('category','',{placeholder:'例如 合同或交付清单',required:true})),field('归属',select('party',Object.entries(parties),'internal'))),
  async data=>{const file=picked(data,'file',12);
   await api('/api/projects/'+idPath(p.id)+'/materials',{name:file.name,category:data.get('category'),party:data.get('party'),data:await encode(file)});
   await reload(1);return '材料已保存。';},'上传');
}
function taskPath(p,task){
 return '/api/projects/'+idPath(p.id)+'/tasks'+(task?'/'+idPath(task.id):'');
}
function saveTask(p,task,values){
 return api(taskPath(p,task),{...values,...(task?{expected_revision:task.revision}:{})},task?'PUT':'POST');
}
function taskInput(task){
 return {title:task.title,party:task.party,due_date:task.due_date,notes:task.notes,done:task.done};
}
function openTask(p,task,reload){
 const d=task||{title:'',party:'internal',due_date:'',notes:'',done:false};
 openDialog(task?'编辑待办':'新建待办',el('div',{cls:'grid'},
  field('待办标题（必填）',input('title',d.title,{required:true}),'',true),
  field('办理方',select('party',Object.entries(parties),d.party)),
  field('截止日期',input('due_date',d.due_date,{type:'date'}),'可不填。'),
  field('待办备注',area('notes',d.notes),'',true),
  el('label',{cls:'actions wide'},input('done','yes',{type:'checkbox',checked:d.done}),' 标为已完成')),
  async data=>{
   await saveTask(p,task,{title:String(data.get('title')).trim(),party:data.get('party'),
    due_date:data.get('due_date'),notes:data.get('notes'),done:data.get('done')==='yes'});
   await reload(task?undefined:1);
   return task?'待办已更新。':'待办已创建。';
  });
}
function showTasks(p){
 const title='项目待办';
 const q=input('task-search','',{type:'search',maxlength:120,placeholder:'待办标题或备注'});
 const state=select('task-state',[['all','全部待办'],['open','未完成'],['done','已完成'],['overdue','已逾期'],['week','未来 7 天']]);
 const tasks=projectCollection(p,'tasks',title,{q,state},task=>{
  const due=task.due_date;
  const late=!task.done&&due&&due<browserDate();
  return ledgerRow('tasks',[
   [el('strong',{},task.title),task.notes?el('p',{cls:'ledger-note task-notes'},task.notes):null],
   parties[task.party]||task.party,due?el('time',{datetime:due},due):'—',
   el('span',{cls:late?'task-late':undefined},task.done?'已完成':late?'已逾期':'待完成'),
   ledgerActions(
    b(task.done?'重新打开':'标为完成',e=>busy(e.currentTarget,async()=>{
     await saveTask(p,task,{...taskInput(task),done:!task.done});await tasks.reload();flash(task.done?'待办已重新打开。':'待办已完成。');
    }),'small'),
    b('编辑',()=>openTask(p,task,tasks.reload),'small'),
    b('移除',e=>busy(e.currentTarget,async()=>{
     if(!window.confirm('移除此待办？'))return;
     await api(taskPath(p,task)+'/remove',{expected_revision:task.revision});await tasks.reload();flash('待办已移除。');
    }),'small danger')),
  ],'task-record');
 },f=>f.q||f.state&&f.state!=='all'?'没有符合条件的待办。':'暂无待办。',()=>({today:browserDate()}));
 return ledgerSection(el('div',{cls:'toolbar'},el('h2',{},title),b('新建待办',()=>openTask(p,null,tasks.reload),'primary')),
  el('div',{cls:'collection-filters'},field('搜索待办',q),field('待办状态',state)),tasks.list,tasks.pager,
  note('逾期和未来 7 天按本机日期，仅含未完成待办。'));
}
function templateSelect(title,onChange){
 const options=s.templates.map(t=>[t.id,t.name+' · '+kindTitle(t.kind)]);
 const node=select('template',options,s.templateId);
 node.onchange=()=>{s.templateId=node.value;onChange();};
 return field(title,node);
}
function templateUpload(){
 openDialog('上传 Word 或 Excel 模板',el('div',{cls:'grid'},
  field('模板文件（必填）',input('file','',{type:'file',accept:'.docx,.xlsx',required:true}),'支持 .docx 或 .xlsx，每份最多 12 MiB。',true),
  note('在 Word 的文字位置或 Excel 的文字单元格写 {{项目名称}}，上传后可把它绑定到你的项目字段。')),
  async data=>{const file=picked(data,'file',12);
   if(!/\.(?:docx|xlsx)$/i.test(file.name))throw Error('只支持 .docx 和 .xlsx 模板。');
   const {template}=await api('/api/templates',{name:file.name,data:await encode(file)});
   await refreshTemplates();s.templateId=template.id;render();return '模板已存入本机库。';},'上传并识别');
}
const boundKinds={field:'读取项目字段',fixed:'固定文字',blank:'留空手写',signature:'PNG 签名图片'};
const extraSources={
 equipment_count:'设备条目数',service_count:'服务条目数',items_count:'全部条目数',
 equipment_total:'设备金额合计',service_total:'服务金额合计',items_total:'全部金额合计',
 equipment_summary:'设备明细摘要',service_summary:'服务明细摘要',items_summary:'全部明细摘要'
};
const itemGroups={equipment:'设备明细',service:'服务明细',items:'全部明细'};
const itemFields={name:'名称',spec:'规格',quantity:'数量',unit:'单位',unit_price:'单价',notes:'备注'};
const itemSource=/^(equipment|service|items)\.([1-9]\d?|1\d\d|200)\.(name|spec|quantity|unit|unit_price|notes)$/;
function allSources(p,t){
 const opts=new Map([...baseFields,...Object.entries(extraSources)]);
 for(const k of Object.keys(p.fields||{}))opts.set('fields.'+k,'自定义 · '+k);
 for(const v of Object.values(t.bindings||{}))
  if(v.kind==='field'&&v.source&&!itemSource.test(v.source)&&!opts.has(v.source))opts.set(v.source,'已保存 · '+v.source);
 return [['','请选择项目字段'],...opts];
}
function bindingFieldEditor(initial,sources,counts){
 const indexed=itemSource.exec(initial);
 let group=indexed?.[1]||'project',projectSource=indexed?'':initial;
 let read=()=>projectSource;
 const slots=new Map(indexed?[[indexed[1],{index:indexed[2],key:indexed[3]}]]:[]);
 const groupSelect=select('source-group',[['project','项目字段'],...Object.entries(itemGroups)],group);
 const controls=el('div',{cls:'binding-source-controls'});
 const node=el('div',{cls:'binding-source'},field('来源分组',groupSelect),controls);
 function show(){
  controls.replaceChildren();
  if(group==='project'){
   const fieldSelect=select('source-field',sources,projectSource);
   fieldSelect.required=true;
   fieldSelect.onchange=()=>{projectSource=fieldSelect.value;};
   controls.append(field('读取字段',fieldSelect));
   read=()=>fieldSelect.value;
   return;
  }
  const last=slots.get(group)||{index:'1',key:'name'};
  slots.set(group,last);
  const slot=input('source-row',last.index,{type:'number',inputmode:'numeric',min:1,max:200,step:1,required:true});
  slot.oninput=()=>{last.index=slot.value;};
  const fieldSelect=select('source-field',Object.entries(itemFields),last.key);
  fieldSelect.onchange=()=>{last.key=fieldSelect.value;};
  controls.append(el('div',{cls:'binding-index-grid'},field('条目序号',slot),field('读取字段',fieldSelect)),
   note('当前项目有 '+counts[group]+' 条；序号可设为 1–200，超出实际条目的位置生成时留空。'));
  read=()=>{
   const index=slot.valueAsNumber;
   if(!Number.isInteger(index)||index<1||index>200)throw Error('明细条目序号须为 1–200 的整数。');
   return group+'.'+index+'.'+fieldSelect.value;
  };
 }
 groupSelect.onchange=()=>{group=groupSelect.value;show();};
 show();
 return {node,value:()=>read()};
}
function showTemplates(p){
 const t=s.templates.find(x=>x.id===s.templateId);
 const intro=ledgerSection(el('div',{cls:'toolbar'},el('h2',{},'模板库'),b('上传模板',templateUpload,t?.markers?.length?'':'primary')));
 const examples=el('div',{cls:'actions template-examples'},link('下载 Word 示例','/api/samples/docx'),link('下载 Excel 示例','/api/samples/xlsx'));
 const chooser=el('div',{cls:'template-chooser'},t?templateSelect('当前模板',()=>render()):null,examples);
 intro.append(chooser);
 if(!t){intro.append(empty('上传模板后即可识别标记、查看位置并设置绑定。'));return intro;}
 if(!t.markers?.length){intro.append(empty('没有识别到标记。请在模板中输入形如 {{项目名称}} 的文字后重新上传。'));return intro;}
 const bindingForm=el('form',{cls:'binding-ledger'});
 const lines=[],sources=allSources(p,t);
 const counts={equipment:0,service:0,items:(p.items||[]).length};
 for(const item of p.items||[])if(item.type==='equipment'||item.type==='service')counts[item.type]++;
 for(const m of t.markers){
  const current=t.bindings?.[m.key];
  const alias=baseFields.find(([,label])=>label===m.key)?.[0];
  const types=[['','请选择绑定方式'],...Object.entries(boundKinds)];
  const mode=select('',types,current?.kind||(alias?'field':''));
  const destination=el('div',{cls:'binding-value'});
  let value=null,sourceEditor=null,fixedText=current?.value||'';
  function refresh(){
   destination.replaceChildren();
   if(mode.value==='field'){
    sourceEditor??=bindingFieldEditor(current?.source||alias||'',sources,counts);
    destination.append(sourceEditor.node);
   }else if(mode.value==='fixed'){
    value=input('',fixedText,{maxlength:2000});value.oninput=()=>{fixedText=value.value;};destination.append(field('填入内容',value));
   }else{value=null;destination.append(note(mode.value==='blank'?'生成时移除标记；模板的下划线和边框仍保留。':mode.value==='signature'?'每次生成时单独选择 PNG，不默认使用旧签名。':'绑定后可重复直出文件。'));}
  }
  mode.required=true;mode.onchange=refresh;refresh();
  const areas=el('details',{},el('summary',{},'查看位置（'+m.locations.length+'）'),el('ul',{},m.locations.map(x=>el('li',{},x))));
  bindingForm.append(el('div',{cls:'record binding',role:'group','aria-label':'标记 '+m.key},el('div',{cls:'binding-marker'},el('code',{},'{{'+m.key+'}}'),areas),field('绑定方式',mode),destination));
  lines.push([m.key,()=>({kind:mode.value,...(mode.value==='field'?{source:sourceEditor.value()}:mode.value==='fixed'?{value:value.value}:{})})]);
 }
 const submit=el('button',{type:'submit',cls:'primary'},'保存绑定');bindingForm.append(el('div',{cls:'actions binding-submit'},submit));
 bindingForm.onsubmit=e=>{e.preventDefault();void busy(submit,async()=>{
  await api('/api/templates/'+idPath(t.id)+'/bindings',{expected_revision:t.revision,bindings:Object.fromEntries(lines.map(([k,read])=>[k,read()]))},'PUT');
  await refreshTemplates();render();flash('模板绑定已保存。');
 });};
 return [intro,ledgerSection(el('div',{cls:'toolbar'},el('h2',{},'标记与绑定'),el('span',{cls:'ledger-meta'},t.markers.length+' 个标记')),
  note('用同一绑定可直接生成不同项目的文件。Excel 签名标记须独占一个单元格。'),bindingForm)];
}
function showOutputs(p){
 const t=s.templates.find(x=>x.id===s.templateId);

 const compose=ledgerSection(el('div',{cls:'toolbar'},el('h2',{},'从项目直出')),
 note('每次生成单独归档，不覆盖已有文件。'));
 if(!t)compose.append(empty('请先在模板与绑定页上传模板。'),b('前往模板与绑定',()=>{s.tab='templates';render();resetFocus();}));
 else{
  const gen=el('form',{cls:'stack generation-form'});gen.append(templateSelect('选择模板',()=>render()));
  const missing=(t.markers||[]).filter(m=>!t.bindings?.[m.key]).map(m=>m.key);
  if(missing.length){gen.append(note('尚未配置：'+missing.join('、')),b('前往设置绑定',()=>{s.tab='templates';render();resetFocus();}));}
  else{
   const signed=Object.entries(t.bindings||{}).filter(([,v])=>v.kind==='signature').map(([k])=>k);
   const controls=signed.map((k,i)=>[k,'png-'+i]);
   if(controls.length){
    gen.append(note('签名图片只盖入当前成品，不会单独入库。它不是数字证书签名或代签。未选文件的签名位置留空。'),
     ...controls.map(([k,name])=>field('位置：'+k,input(name,'',{type:'file',accept:'.png,image/png'}),'只接受 PNG，最多 2 MiB。')),
     el('label',{cls:'consent'},input('signature_confirmed','yes',{type:'checkbox'}),' 我有权使用本次选中的签名图片，并确认仅盖入当前所选位置。'));
   }
   const start=el('button',{type:'submit',cls:'primary'},'生成并归档');
   gen.append(el('div',{cls:'actions'},start));
   gen.onsubmit=e=>{e.preventDefault();void busy(start,async()=>{
    const data=new FormData(gen),entries=[];
    for(const [k,ctrl] of controls){
     const img=data.get(ctrl);if(!img?.size)continue;
     picked(data,ctrl,2);if(!/\.png$/i.test(img.name))throw Error('签名只接受 PNG 文件。');
     entries.push([k,img]);
    }
    const agree=data.get('signature_confirmed')==='yes';
    if(entries.length&&!agree)throw Error('请确认你有权使用选中的签名图片。');
    const signatures=Object.fromEntries(await Promise.all(entries.map(async ([k,img])=>[k,{name:img.name,data:await encode(img)}])));
    const {output}=await api('/api/projects/'+idPath(p.id)+'/generate',{template_id:t.id,signatures,signature_confirmed:agree});
    for(const [,name] of controls)gen.elements.namedItem(name).value='';
    const consent=gen.elements.namedItem('signature_confirmed');if(consent)consent.checked=false;
    await history.reload(1);flash('文件已生成并归档：'+output.name);
    document.getElementById('download-'+output.id)?.focus();
   });};
  }
  compose.append(gen);
 }
 const q=input('output-search','',{type:'search',maxlength:120,placeholder:'文件名或模板名'});
 const kind=select('output-kind',[['','全部格式'],['docx','Word · DOCX'],['xlsx','Excel · XLSX']]);
 const title='生成记录';
 const history=projectCollection(p,'outputs',title,{q,kind},o=>ledgerRow('outputs',[
  [el('strong',{},o.name),note([o.template_name,o.template_revision&&'模板版本 '+o.template_revision].filter(Boolean).join(' · ')),
   o.sha256?el('details',{},el('summary',{},'校验摘要'),el('code',{},o.sha256)):null],
  o.kind==='docx'?'Word':o.kind==='xlsx'?'Excel':o.kind||'—',
  o.created_at?el('time',{datetime:o.created_at},dateLabel(o.created_at)):'—',
  ledgerActions(el('a',{cls:'button',id:'download-'+o.id,href:'/api/outputs/'+idPath(o.id)+'/download'},'下载成品'),
    link('生成凭据','/api/outputs/'+idPath(o.id)+'/receipt')),
 ]),f=>f.q||f.kind?'没有符合条件的成品。':'暂无成品文件。');
 const archive=ledgerSection(el('div',{cls:'toolbar'},el('h2',{},title)),
  el('div',{cls:'collection-filters'},field('搜索成品',q),field('成品格式',kind)),history.list,history.pager);
 return [compose,archive];
}
$('new-project').onclick=()=>openProject();
(async()=>{
 try{
  await Promise.all([refreshList(),refreshTemplates()]);
  const first=$('projects').querySelector('[data-project]')?.dataset.project;
  if(first&&!s.detail)await loadProject(first);else if(!s.detail)render();
 }catch(e){if(!s.detail)render();flash(e.message,true);}
})();
