<script>
// Keep paging and filters per project/view, as in the original workbench.
const viewFilters = new Map()
</script>

<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { Button, Form, Input, Modal, Select, Table } from 'ant-design-vue'
import { api, parties, itemType, today, encodeFile, checkedFile, projectPayload } from './shared.js'
import { normalizeDeviceImage } from './deviceImage.js'

const props = defineProps({ project: {type: Object, required: true}, tab: {type: String, required: true} })
const emit = defineEmits(['reload-project', 'notice'])
const headings = { items:'设备与服务明细', tasks:'项目待办', materials:'项目材料' }
const heading = computed(() => headings[props.tab])
const actionLabel = { items:'登记条目', tasks:'新建待办', materials:'上传材料' }
const typeOptions = Object.entries(itemType).map(([value,label]) => ({value,label}))
const partyOptions = Object.entries(parties).map(([value,label]) => ({value,label}))
const taskStates = [['all','全部待办'],['open','未完成'],['done','已完成'],['overdue','已逾期'],['week','未来 7 天']].map(([value,label]) => ({value,label}))
const cell = (title,key,mobile=false,align=undefined) => ({ title,key,dataIndex:key,align,...(mobile?{responsive:['sm']}:{} ) })
const columnSets = {
 items: [cell('名称','name'),cell('类别','type',true),cell('数量','quantity',true,'right'),cell('单价','unit_price',true,'right'),cell('明细金额','line_amount',true,'right'),cell('税率','tax_rate',true,'right'),cell('操作','action')],
 tasks: [cell('待办事项','title'),cell('办理方','party',true),cell('截止日期','due_date',true),cell('状态','status',true),cell('操作','action')],
 materials: [cell('文件名','name'),cell('分类','category',true),cell('归属','party',true),cell('操作','action')],
}
const index = ref(1)
const query = ref('')
const filter = ref('')
const records = shallowRef([])
const total = ref(0)
const busyList = ref(false)
const listError = ref('')
const size = 20
const last = computed(() => Math.max(1,Math.ceil(total.value/size)))
const rowKey = row => row.id ?? row.__index
const data = computed(() => props.tab==='items' ? (props.project.items||[]).map((item,__index)=>({...item,__index})) : records.value)
const searchLabel = computed(() => props.tab==='tasks'?'搜索待办':'搜索材料')
const filterLabel = computed(() => props.tab==='tasks'?'待办状态':'材料归属')
const filterOptions = computed(() => props.tab==='tasks' ? taskStates : [{value:'',label:'全部归属'},...partyOptions])
const emptyText = computed(() => {
 if (listError.value) return '未能读取列表。'
 if (busyList.value) return '正在读取…'
 if (props.tab==='items') return '暂无设备或服务。'
 const filtered = query.value || (filter.value && filter.value!=='all')
 return props.tab==='tasks' ? (filtered?'没有符合条件的待办。':'暂无待办。') : (filtered?'没有符合条件的材料。':'暂无项目材料。')
})
const path = computed(() => '/api/projects/'+encodeURIComponent(props.project.id))
const notice = (message,error=false) => emit('notice',{message,error})
let controller, seq = 0, timer
function filterKey(){ return props.project.id+'/'+props.tab }
function remember(page){
 const key=filterKey()
 viewFilters.delete(key)
 viewFilters.set(key,{query:query.value,filter:filter.value,page})
 if(viewFilters.size>36) viewFilters.delete(viewFilters.keys().next().value)
}
function cancelRead(){
 clearTimeout(timer)
 controller?.abort()
 ++seq
}
async function reload(page=index.value,focus=false){
 cancelRead()
 if (props.tab==='items') return
 const stamp=seq, tab=props.tab
 const request=new AbortController()
 controller=request
 index.value=page
 remember(page)
 busyList.value=true
 listError.value=''
 const params=new URLSearchParams({page:String(page),page_size:String(size)})
 if(query.value.trim()) params.set('q',query.value.trim())
 if(tab==='tasks'){
  params.set('state',filter.value||'all')
  params.set('today',today())
 } else if(filter.value) params.set('party',filter.value)
 try{
  const response=await api(path.value+'/'+tab+'?'+params,undefined,'GET',request.signal)
  if(stamp!==seq) return
  if(!Array.isArray(response[tab])||!Number.isSafeInteger(response.total)||response.total<0||
     !Number.isSafeInteger(response.page)||response.page<1||!Number.isSafeInteger(response.page_size)||response.page_size<1)
   throw new Error('列表响应无效，请重试。')
  if(page>Math.max(1,Math.ceil(response.total/response.page_size)))
   return reload(Math.max(1,Math.ceil(response.total/response.page_size)),focus)
  index.value=response.page
  remember(response.page)
  total.value=response.total
  records.value=response[tab]
  if(focus) { await nextTick(); pagerStatus.value?.focus({preventScroll:true}) }
 }catch(e){
  if(stamp!==seq||e.name==='AbortError') return
  listError.value=e.message
  records.value=[]
  total.value=0
 }finally{
  if(stamp===seq) busyList.value=false
 }
}
const tableWrap=ref()
function labelTable(el,{value}){
 el.querySelector('table')?.setAttribute('aria-label',value)
}
const vLabelTable={mounted:labelTable,updated:labelTable}
const pagerStatus=ref()
function onQuery(value){
 query.value=value??''
 remember(1)
 cancelRead()
 busyList.value=true
 records.value=[]
 listError.value=''
 timer=setTimeout(()=>reload(1),200)
}
function onFilter(value){
 filter.value=value||''
 records.value=[]
 void reload(1)
}
watch([()=>props.project.id,()=>props.tab],()=>{
 const saved=viewFilters.get(filterKey())
 query.value=saved?.query??''
 filter.value=saved?.filter??(props.tab==='tasks'?'all':'')
 records.value=[]
 total.value=0
 listError.value=''
 busyList.value=false
 void reload(saved?.page??1)
},{immediate:true})
onBeforeUnmount(cancelRead)
const taskBody = record => ({title:record.title,party:record.party,due_date:record.due_date,notes:record.notes,done:record.done})
const taskPath = record => path.value+'/tasks'+(record?'/'+encodeURIComponent(record.id):'')
const taskState = row => row.done?'已完成':row.due_date&&row.due_date<today()?'已逾期':'待完成'
const taskLate = row => taskState(row)==='已逾期'
const quantity = row => [row.quantity,row.unit].filter(Boolean).join(' ')||'—'
const uploadFile=ref(null)
const deviceFile=ref(null)
const deviceInput=ref()
const removeDeviceImage=ref(false)
const imageFailed=ref(false)
let active=true
onBeforeUnmount(()=>{ active=false })
const moneyFields=[['line_amount','明细金额'],['tax_rate','税率（%）']]
const displayMoney = value => value === '' || value == null ? '—' : value
const displayTax = value => value === '' || value == null ? '—' : value + '%'
const hasImage = record => record?.type==='equipment' && /^[a-f0-9]{32}$/.test(record.image_id)
const imageUrl = record => path.value+'/device-images/'+encodeURIComponent(record.image_id)
function clearDeviceFile(){
 deviceFile.value=null
 if(deviceInput.value) deviceInput.value.value=''
}
function markRemoveDeviceImage(){
 clearDeviceFile()
 removeDeviceImage.value=true
}
function chooseDeviceFile(event){
 deviceFile.value=event.target.files?.[0]||null
 if(deviceFile.value) removeDeviceImage.value=false
}
const itemNames=[['name','名称（必填）'],['spec','规格 / 服务范围'],['quantity','数量'],['unit','单位'],['unit_price','单价'],['notes','备注']]
const modal=reactive({open:false,kind:'',title:'',error:'',busy:false,record:null,rowPosition:-1})
const form=reactive({})
watch(()=>form.type,type=>{ if(type!=='equipment') clearDeviceFile() })
let opener, restoreToRow=false
const dialogTarget = computed(()=>modal.record?.name??modal.record?.title??'')
const modalSubmit = computed(()=>modal.kind==='remove'?'确认移除':props.tab==='materials'?'上传':'保存')
function begin(kind,record,event){
 modal.error=''
 modal.busy=false
 modal.kind=kind
 modal.record=record??null
 opener=event?.currentTarget??document.activeElement
 restoreToRow=false
 modal.rowPosition=[...tableWrap.value?.querySelectorAll('.ledger-row')||[]].indexOf(opener?.closest('.ledger-row'))
 for(const key of Object.keys(form)) delete form[key]
 uploadFile.value=null
 clearDeviceFile()
 removeDeviceImage.value=false
 imageFailed.value=false
 if(kind==='photo'){
  modal.title='设备图片'
 }else if(kind==='remove'){
  modal.title={items:'移除设备或服务',tasks:'移除待办',materials:'移除项目材料'}[props.tab]
 }else if(props.tab==='items'){
  modal.title=record?'编辑设备或服务':'登记设备或服务'
  Object.assign(form,{type:record?.type||'equipment'},Object.fromEntries([...itemNames,...moneyFields].map(([k])=>[k,record?.[k]??''])))
 }else if(props.tab==='tasks'){
  modal.title=record?'编辑待办':'新建待办'
  Object.assign(form,record?taskBody(record):{title:'',party:'internal',due_date:'',notes:'',done:false})
 }else{
  modal.title='上传项目材料'
  Object.assign(form,{category:'',party:'internal'})
 }
 modal.open=true
}
function focusDialog(selector){
 document.querySelector('.promaga-ledger-dialog '+selector)?.focus()
}
watch(()=>modal.open,async (open)=>{
 if(!open) return
 await nextTick()
 if(modal.open) focusDialog(modal.kind==='remove'||modal.kind==='photo'?'.ledger-cancel':'.ledger-initial')
},{flush:'post'})
function afterClose(){
 if(opener?.isConnected) opener.focus()
 else if(restoreToRow){
  const rows=[...tableWrap.value?.querySelectorAll('.ledger-row')||[]]
  const row=rows[Math.min(Math.max(0,modal.rowPosition),rows.length-1)]
  ;(row?.querySelector('.ledger-remove')||document.querySelector('[role=tab][aria-selected=true]'))?.focus()
 }else document.querySelector('[role=tab][aria-selected=true]')?.focus()
}
function close(){
 if(!modal.busy) modal.open=false
}
function saveItem(items){
 return api(path.value,{...projectPayload(props.project),items},'PUT')
}
async function submit(){
 if(modal.busy || !modal.open) return
 modal.busy=true
 modal.error=''
 const tab=props.tab, record=modal.record, projectId=props.project.id
 const stillCurrent=()=>active && props.project.id===projectId && props.tab===tab
 try{
  let message
  if(modal.kind==='remove'){
   if(tab==='items'){
    const {project:saved}=await saveItem((props.project.items||[]).filter((_,i)=>i!==record.__index))
    if(!stillCurrent()) return
    emit('reload-project',saved)
    message='条目已移除。'
   }else if(tab==='tasks'){
    await api(taskPath(record)+'/remove',{expected_revision:record.revision})
    await reload()
    message='待办已移除。'
   }else{
    await api('/api/materials/'+encodeURIComponent(record.id)+'/remove',{})
    await reload()
    message='材料已移除。'
   }
   restoreToRow=true
  }else if(tab==='items'){
   if(!form.name.trim()) throw new Error('请填写名称。')
   const items=[...(props.project.items||[])]
   const next=Object.fromEntries(Object.entries(form).map(([k,v])=>[k,String(v??'').trim()]))
   if(next.line_amount && !/^\d{1,12}(?:\.\d{1,2})?$/.test(next.line_amount))
    throw new Error('明细金额须为非负数字，整数最多 12 位，小数最多 2 位。')
   if(next.tax_rate && (!/^\d{1,3}(?:\.\d{1,4})?$/.test(next.tax_rate) || Number(next.tax_rate)>100))
    throw new Error('税率须在 0–100% 之间，小数最多 4 位。')
   if(hasImage(record)) next.image_id=next.type==='equipment'&&!removeDeviceImage.value?record.image_id:''
   if(next.type==='equipment'&&deviceFile.value) next.image_data=await normalizeDeviceImage(deviceFile.value)
   if(!stillCurrent() || modal.record!==record) return
   if(record) items[record.__index]=next
   else items.push(next)
   const {project:saved}=await saveItem(items)
   if(!stillCurrent()) return
   emit('reload-project',saved)
   message='项目明细已保存。'
  }else if(tab==='tasks'){
   if(!form.title.trim()) throw new Error('请填写待办名称。')
   await api(taskPath(record),{...form,title:form.title.trim(),...(record?{expected_revision:record.revision}:{})},record?'PUT':'POST')
   await reload(record?index.value:1)
   message=record?'待办已更新。':'待办已创建。'
  }else{
   const file=checkedFile(uploadFile.value,12)
   await api(path.value+'/materials',{name:file.name,category:form.category,party:form.party,data:await encodeFile(file)})
   await reload(1)
   message='材料已保存。'
  }
  if(!stillCurrent()) return
  modal.open=false
  notice(message)
 }catch(e){
  if(!stillCurrent()) return
  modal.error=e.message
  await nextTick()
  focusDialog('.ledger-modal-error')
 }finally{
  modal.busy=false
 }
}
const changing=ref('')
async function toggle(record){
 if(changing.value) return
 changing.value=record.id
 try{
  await api(taskPath(record),{...taskBody(record),done:!record.done,expected_revision:record.revision},'PUT')
  await reload()
  notice(record.done?'待办已重新打开。':'待办已完成。')
 }catch(e){ notice(e.message,true) }
 finally{ changing.value='' }
}
</script>

<template>
 <section class="ledger-view ant-ledger">
  <header class="toolbar">
   <h2>{{ heading }}</h2>
   <Button type="primary" @click="begin('edit',null,$event)">{{ actionLabel[tab] }}</Button>
  </header>
  <div v-if="tab!=='items'" class="ant-ledger-filters">
   <label class="field">{{ searchLabel }}
    <Input :aria-label="searchLabel" type="search" :value="query" :maxlength="120"
           :placeholder="tab==='tasks'?'待办标题或备注':'文件名或分类'" @update:value="onQuery" />
   </label>
   <label class="field">{{ filterLabel }}
    <Select :aria-label="filterLabel" :value="filter" :options="filterOptions" @update:value="onFilter" />
   </label>
  </div>
  <div ref="tableWrap" v-label-table="heading" class="ant-ledger-table" :aria-busy="busyList">
   <Table :columns="columnSets[tab]" :data-source="data" :row-key="rowKey" :pagination="false"
          :custom-row="()=>({class:'record ledger-row'})" size="small" :aria-label="heading">
    <template #emptyText>{{ emptyText }}</template>
    <template #bodyCell="{column,record}">
     <template v-if="column.key==='name'||column.key==='title'">
      <strong>{{ record[column.key] }}</strong>
      <p v-if="record.spec" class="ledger-meta">{{ record.spec }}</p>
      <p v-if="record.notes" class="ledger-note">{{ record.notes }}</p>
      <template v-if="tab==='items'">
       <p class="ledger-narrow ledger-meta">{{ itemType[record.type] }} · 数量 {{ quantity(record) }} · 单价 {{ record.unit_price||'—' }}</p>
       <p class="ledger-narrow ledger-meta">明细金额 {{ displayMoney(record.line_amount) }} · 税率 {{ displayTax(record.tax_rate) }}</p>
      </template>
      <p class="ledger-narrow ledger-meta" v-else-if="tab==='tasks'">{{ parties[record.party] }} · {{ record.due_date||'无截止日期' }} · <span :class="{'late-text':taskLate(record)}">{{ taskState(record) }}</span></p>
      <p class="ledger-narrow ledger-meta" v-else>{{ record.category }} · {{ parties[record.party] }}</p>
     </template>
     <template v-else-if="column.key==='type'">{{ itemType[record.type] }}</template>
     <template v-else-if="column.key==='quantity'">{{ quantity(record) }}</template>
     <template v-else-if="column.key==='unit_price'">{{ record.unit_price||'—' }}</template>
     <template v-else-if="column.key==='line_amount'">{{ displayMoney(record.line_amount) }}</template>
     <template v-else-if="column.key==='tax_rate'">{{ displayTax(record.tax_rate) }}</template>
     <template v-else-if="column.key==='party'">{{ parties[record.party] }}</template>
     <template v-else-if="column.key==='due_date'"><time v-if="record.due_date" :datetime="record.due_date">{{record.due_date}}</time><span v-else>—</span></template>
     <template v-else-if="column.key==='status'"><span :class="{'late-text':taskLate(record)}">{{ taskState(record) }}</span></template>
     <template v-else-if="column.key==='action'">
      <div class="ledger-row-actions">
       <Button v-if="tab==='tasks'" type="link" :disabled="Boolean(changing)" @click="toggle(record)">{{record.done?'重新打开':'标为完成'}}</Button>
       <Button v-if="tab!=='materials'" type="link" @click="begin('edit',record,$event)">编辑</Button>
       <Button v-else type="link" :href="'/api/materials/'+encodeURIComponent(record.id)+'/download'">下载</Button>
       <Button v-if="tab==='items'&&hasImage(record)" type="link" @click="begin('photo',record,$event)">查看图片</Button>
       <Button type="link" danger class="ledger-remove" @click="begin('remove',record,$event)">移除</Button>
      </div>
     </template>
    </template>
   </Table>
  </div>
  <div v-if="tab!=='items'" class="collection-page">
   <p ref="pagerStatus" class="collection-status" tabindex="-1" role="status">{{ busyList?'正在读取…':listError|| (total?'第 '+index+' / '+last+' 页 · 共 '+total+' 条':'共 0 条') }}</p>
   <Button v-if="listError" size="small" @click="reload()">重试</Button>
   <Button v-else size="small" :disabled="busyList||index<=1" @click="reload(index-1,true)">上一页</Button>
   <Button v-if="!listError" size="small" :disabled="busyList||index>=last" @click="reload(index+1,true)">下一页</Button>
  </div>
  <p v-if="tab==='tasks'" class="help">逾期和未来 7 天按本机日期，仅含未完成待办。</p>

  <Modal transition-name="" mask-transition-name="" :open="modal.open" :title="modal.title" :closable="!modal.busy" :keyboard="!modal.busy"
         :mask-closable="false" :focus-trigger-after-close="false" wrap-class-name="promaga-ledger-dialog"
         @cancel="close" :after-close="afterClose">
   <p v-if="modal.kind==='remove'" class="ledger-confirm-copy">
    将移除「<strong>{{ dialogTarget }}</strong>」。<span v-if="tab==='items'">已生成文件不受影响。</span><span v-else>此操作无法撤销。</span>
   </p>
   <div v-else-if="modal.kind==='photo'" class="device-image-preview">
    <p>{{ dialogTarget }}</p>
    <img v-if="!imageFailed&&hasImage(modal.record)" :src="imageUrl(modal.record)" :alt="dialogTarget+'的设备图片'" @error="imageFailed=true">
    <p v-else role="status">图片无法读取，请在编辑中检查或重新选择。</p>
   </div>
   <Form v-else layout="vertical" :model="form" :disabled="modal.busy" @finish="submit">
    <template v-if="tab==='items'">
     <Form.Item label="类型" html-for="ledger-item-type"><Select id="ledger-item-type" v-model:value="form.type" aria-label="类型" :options="typeOptions" /></Form.Item>
     <Form.Item v-for="[key,label] in itemNames" :key="key" :label="label" :required="key==='name'">
      <Input.TextArea v-if="key==='notes'" v-model:value="form[key]" :aria-label="label" :maxlength="2000" :rows="2"/>
      <Input v-else :class="{'ledger-initial':key==='name'}" v-model:value="form[key]" :aria-label="label" :maxlength="160" :inputmode="key==='quantity'||key==='unit_price'?'decimal':undefined" />
     </Form.Item>
     <div class="ledger-money-fields">
      <Form.Item v-for="[key,label] in moneyFields" :key="key" :label="label" :html-for="'ledger-item-'+key">
       <Input :id="'ledger-item-'+key" v-model:value="form[key]" :aria-label="label" inputmode="decimal" :maxlength="16"/>
      </Form.Item>
     </div>
     <p class="ledger-meta ledger-money-help">按本条明细填写，彼此独立，不会改写项目订单金额或自动计算税额。可留空。</p>
     <Form.Item v-if="form.type==='equipment'" label="设备图片"
                extra="可选 PNG 或 JPEG，原图不超过 6 MiB；在本机转换后保存。">
      <div v-if="hasImage(modal.record)&&!removeDeviceImage" class="device-image-current">
       <img v-if="!imageFailed" :src="imageUrl(modal.record)" alt="当前设备图片" @error="imageFailed=true">
       <span v-else>当前图片无法读取</span>
       <Button size="small" :disabled="modal.busy" @click="markRemoveDeviceImage">移除图片</Button>
      </div>
      <p v-if="removeDeviceImage" class="ledger-meta">保存后移除原图片。</p>
      <input ref="deviceInput" class="device-image-file" type="file" aria-label="设备图片文件"
             accept=".png,.jpg,.jpeg,image/png,image/jpeg" :disabled="modal.busy" @change="chooseDeviceFile">
      <Button v-if="deviceFile" type="link" size="small" :disabled="modal.busy" @click="clearDeviceFile">取消选择图片</Button>
     </Form.Item>
     <p v-else-if="hasImage(modal.record)" class="ledger-meta">改为服务后，保存时将移除原设备图片。</p>
    </template>
    <template v-else-if="tab==='tasks'">
     <Form.Item label="待办标题（必填）" required><Input class="ledger-initial" v-model:value="form.title" aria-label="待办标题（必填）" :maxlength="160"/></Form.Item>
     <Form.Item label="办理方"><Select v-model:value="form.party" aria-label="办理方" :options="partyOptions"/></Form.Item>
     <Form.Item label="截止日期"><Input v-model:value="form.due_date" aria-label="截止日期" type="date"/></Form.Item>
     <Form.Item label="待办备注"><Input.TextArea v-model:value="form.notes" aria-label="待办备注" :maxlength="2000" :rows="2"/></Form.Item>
     <Form.Item><label><input v-model="form.done" type="checkbox"/> 标为已完成</label></Form.Item>
    </template>
    <template v-else>
     <Form.Item label="材料文件（必填）" required extra="每份最多 12 MiB。">
      <input class="ledger-initial" type="file" aria-label="材料文件（必填）" @change="uploadFile=$event.target.files?.[0]||null"/>
     </Form.Item>
     <Form.Item label="材料类别"><Input v-model:value="form.category" aria-label="材料类别" placeholder="例如 合同或交付清单" :maxlength="160"/></Form.Item>
     <Form.Item label="归属"><Select v-model:value="form.party" aria-label="归属" :options="partyOptions"/></Form.Item>
    </template>
    <button type="submit" hidden aria-hidden="true" tabindex="-1"></button>
   </Form>
   <p v-if="modal.error" class="ledger-modal-error" role="alert" tabindex="-1">{{ modal.error }}</p>
   <template #footer>
    <Button class="ledger-cancel" :disabled="modal.busy" @click="close">{{ modal.kind==='photo'?'关闭':'取消' }}</Button>
    <Button v-if="modal.kind!=='photo'" type="primary" :danger="modal.kind==='remove'" :loading="modal.busy" @click="submit">{{ modalSubmit }}</Button>
   </template>
  </Modal>
 </section>
</template>

<style scoped>
.ant-ledger-filters {display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:12px;margin:0 0 14px;}
.ant-ledger-filters .field {display:grid;gap:5px;min-width:0;}
.ant-ledger-table :deep(.ant-table-thead > tr > th) {font-weight:600;}
.ant-ledger-table :deep(.ant-table-cell) {overflow-wrap:anywhere;}
.ledger-row-actions {display:flex;flex-wrap:wrap;align-items:baseline;gap:0 10px;}
.ledger-row-actions :deep(.ant-btn) {height:auto;min-height:32px;padding:2px 0;white-space:normal;}
.ledger-note,.ledger-meta {margin:2px 0 0;font-size:.88em;line-height:1.4;white-space:pre-wrap;}
.ledger-narrow {display:none;}
.late-text {font-weight:600;color:#a12027;}
.ledger-modal-error {padding:8px 10px;color:#9b171e;background:#fff2f0;border-inline-start:2px solid #c12d34;}
.ledger-confirm-copy {overflow-wrap:anywhere;}
.ledger-money-fields {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;}
.ledger-money-help {margin:-12px 0 14px;}
.device-image-current {display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-block:2px 10px;}
.device-image-current img {display:block;max-width:96px;max-height:64px;object-fit:contain;}
.device-image-file {max-width:100%;}
.device-image-preview img {display:block;max-width:100%;max-height:60vh;object-fit:contain;margin-inline:auto;}
.device-image-preview p {overflow-wrap:anywhere;}
@media(max-width:575px){
 .ledger-narrow {display:block;}
 .ant-ledger-table :deep(.ant-table-cell){padding-inline:7px;}
 .ledger-row-actions {gap:0 9px;}
}
@media(max-width:360px){.ant-ledger-filters {grid-template-columns:minmax(0,1fr);gap:8px;}}
</style>
