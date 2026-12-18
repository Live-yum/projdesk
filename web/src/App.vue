<script setup>
import { computed, defineAsyncComponent, h, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Alert, Button, ConfigProvider, Drawer, Form, FormItem, Input, Modal, Select, Spin } from 'ant-design-vue'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import { api, baseFields, statusLabels, tabLabels } from './shared.js'
import './shell.css'

const localView = loader => defineAsyncComponent({
  loader,
  delay: 120,
  loadingComponent: { render: () => h('p', { role:'status' }, '正在加载页面…') },
  errorComponent: { render: () => h('p', { role:'alert' }, '页面未能加载，请刷新浏览器。') },
})
const LedgerViews = localView(() => import('./LedgerViews.vue'))
const OfficeView = localView(() => import('./OfficeView.vue'))

const nonce = document.querySelector('meta[name="promaga-style-nonce"]')?.content
const antTheme = {
  token: {
    colorPrimary: '#8c3b2c', colorError: '#922f34', colorText: '#26231f', colorTextSecondary: '#5c554d',
    colorLink: '#514b44', colorLinkHover: '#712c21', colorLinkActive: '#712c21',
    colorBgContainer: '#fffdfa', colorBgElevated: '#fffdfa', colorBorder: '#84796d', colorSplit: '#dbd5cd',
    borderRadius: 3, controlHeight: 38, fontSize: 14,
    fontFamily: 'system-ui, "Microsoft YaHei", "PingFang SC", sans-serif',
  },
  components: {
    Button: { primaryShadow: 'none', defaultShadow: 'none', dangerShadow: 'none' },
    Modal: { contentBg: '#fffdfa', headerBg: '#fffdfa', footerBg: '#fffdfa' },
    Table: { headerBg: '#f1eee8', rowHoverBg: '#f1eee8', headerSplitColor: '#dbd5cd' },
  },
}
const tabs = Object.entries(tabLabels)
const stateChoices = Object.entries(statusLabels).map(([value,label]) => ({ value,label }))
const filterChoices = [{value:'',label:'全部状态'}, ...stateChoices]
const PAGE_SIZE = 20
const project = ref(null)
const tab = ref('project')
const templateId = ref('')
const noticeState = ref(null)
const booting = ref(true)
const detailBusy = ref(false)
const search = ref('')
const statusFilter = ref('')
const results = ref([])
const pager = reactive({page:1,total:0,size:PAGE_SIZE})
const listBusy = ref(false)
const listError = ref('')
let listController, detailController, timer
const pages = computed(() => Math.max(1,Math.ceil(pager.total/pager.size)))
const officeActive = computed(() => tab.value === 'templates' || tab.value === 'outputs')
const selectedFields = computed(() => baseFields.filter(([key]) => !['name','code','status','notes'].includes(key)))
const customFields = computed(() => Object.entries(project.value?.fields ?? {}))
const showEditor = ref(false)
const editing = ref(false)
const saving = ref(false)
const editorError = ref('')
const formRef = ref()
const draft = ref({})
const custom = ref([])
const focusCustom = ref(false)
let editorOwner, nextCustomId = 0
const narrowViewport = matchMedia('(max-width: 820px)')
const compactIndex = ref(narrowViewport.matches)
const indexOpen = ref(false)
let indexCloseAction = 'trigger'

function showIndex() {
  indexCloseAction = 'trigger'
  indexOpen.value = true
}
function hideIndex(action='trigger') {
  indexCloseAction = action
  indexOpen.value = false
}
function afterIndexChange(open) {
  if (open && indexOpen.value) {
    document.getElementById('filter')?.focus({preventScroll:true})
  } else if (!open && !indexOpen.value && compactIndex.value) {
    const action=indexCloseAction
    indexCloseAction='trigger'
    if (action==='create') {
      document.getElementById('project-index-trigger')?.focus({preventScroll:true})
      editProject(null)
    } else if (action==='selected') {
      document.getElementById('tab-'+tab.value)?.focus({preventScroll:true})
    } else {
      document.getElementById('project-index-trigger')?.focus({preventScroll:true})
    }
  }
}
function keepIndexFocus(event) {
  if (!indexOpen.value || event.key!=='Tab') return
  const drawer=document.querySelector('.project-index-drawer')
  const focusable=[...drawer?.querySelectorAll('button:not([disabled]), input:not([disabled]), [tabindex="0"]')||[]]
    .filter(element => element.getClientRects().length && element.tabIndex >= 0)
  const first=focusable[0], last=focusable.at(-1), active=document.activeElement
  if (event.shiftKey && (!drawer?.contains(active) || active===first)) {
    if (last) { event.preventDefault(); last.focus() }
  } else if (!event.shiftKey && (!drawer?.contains(active) || active===last)) {
    if (first) { event.preventDefault(); first.focus() }
  }
}
function onViewportChange(event) {
  const indexHadFocus=document.getElementById('project-index')?.contains(document.activeElement)
  compactIndex.value=event.matches
  hideIndex()
  if(indexHadFocus) void nextTick(() => document.getElementById(event.matches?'project-index-trigger':'filter')?.focus({preventScroll:true}))
}
async function selectProject(id) {
  if (await loadProject(id) && compactIndex.value && indexOpen.value) hideIndex('selected')
}
function createFromIndex() {
  if (compactIndex.value) hideIndex('create')
  else editProject(null)
}


function notice(message, error=false) {
  if (typeof message === 'object' && message) ({message,error=false} = message)
  noticeState.value = message ? {message,error} : null
}
function errText(e) { return e?.message || '操作未能完成，请重试。' }
async function loadList(page=1) {
  clearTimeout(timer)
  listController?.abort()
  const ctl = new AbortController()
  listController = ctl; listBusy.value = true; listError.value = ''
  const params = new URLSearchParams({page:String(page),page_size:String(PAGE_SIZE)})
  if (search.value.trim()) params.set('q',search.value.trim())
  if (statusFilter.value) params.set('status',statusFilter.value)
  try {
    const data = await api('/api/projects?'+params,undefined,'GET',ctl.signal)
    if (ctl !== listController) return
    if (!Array.isArray(data.projects) || !Number.isSafeInteger(data.total) || data.total < 0 ||
      !Number.isSafeInteger(data.page) || data.page < 1 || !Number.isSafeInteger(data.page_size) || data.page_size < 1) {
      throw Error('列表响应无效，请重试。')
    }
    const last = Math.max(1,Math.ceil(data.total/data.page_size))
    if (page > last) return loadList(last)
    results.value = data.projects
    Object.assign(pager,{page:data.page,total:data.total,size:data.page_size})
  } catch (e) {
    if (ctl === listController && e.name !== 'AbortError') {
      results.value = []; listError.value = errText(e)
    }
  } finally {
    if (ctl === listController) listBusy.value = false
  }
}
function queueSearch() {
  clearTimeout(timer)
  listController?.abort(); listController = null
  results.value = []; listBusy.value = true; listError.value = ''
  timer = setTimeout(() => void loadList(),200)
}
watch(search, queueSearch, {flush:'sync'})
watch(statusFilter, () => void loadList(), {flush:'sync'})
async function loadProject(id,{keepTab=false}={}) {
  detailController?.abort()
  const ctl = new AbortController(); detailController = ctl
  detailBusy.value = true; notice('')
  try {
    const data = await api('/api/projects/'+encodeURIComponent(id),undefined,'GET',ctl.signal)
    if (ctl !== detailController) return
    project.value = data.project
    if (!keepTab) tab.value = 'project'
    return true
  } catch (e) {
    if (ctl === detailController && e.name !== 'AbortError') notice(errText(e),true)
  } finally {
    if (ctl === detailController) detailBusy.value = false
  }
}
async function reloadProject() {
  if (project.value?.id) await loadProject(project.value.id,{keepTab:true})
}
async function changeTab(key,{focus=false}={}) {
  if (!tabs.some(([id]) => id === key)) return
  tab.value = key; notice('')
  if (focus) { await nextTick(); document.getElementById('tab-'+key)?.focus() }
}
function handleTabKeys(event,index) {
  const n=tabs.length
  const next=({ArrowLeft:(index+n-1)%n,ArrowRight:(index+1)%n,Home:0,End:n-1})[event.key]
  if (next===undefined) return
  event.preventDefault(); void changeTab(tabs[next][0],{focus:true})
}
function projectLabel(p) {
  return [p.code,statusLabels[p.status] ?? p.status].filter(Boolean).join(' · ')
}
function addField(name='', value='', focus=false) {
  const id=nextCustomId++
  custom.value.push({id,name,value})
  if(focus) void nextTick(() => document.getElementById('project-field-'+id)?.focus())
}
function editProject(p,customOnly=false) {
  editorOwner = document.activeElement
  editing.value = Boolean(p); editorError.value = ''
  draft.value = Object.fromEntries(baseFields.map(([key]) => [key,p?.[key] ?? (key==='status'?'planning':'')]))
  custom.value = []
  for (const [name,value] of Object.entries(p?.fields ?? {})) addField(name,value)
  if(customOnly && !custom.value.length) addField()
  focusCustom.value=customOnly
  showEditor.value=true
}
function focusEditor(open) {
  if (!open) return
  const id = focusCustom.value ? 'project-field-'+custom.value[0]?.id : 'project-edit-name'
  void nextTick(() => requestAnimationFrame(() => {
    if (showEditor.value) document.getElementById(id)?.focus()
  }))
}
watch(showEditor,focusEditor,{flush:'post'})
function closeEditor() { if (!saving.value) showEditor.value=false }
function restoreEditorFocus() {
  if (showEditor.value) return
  if (editorOwner instanceof HTMLElement && editorOwner.isConnected) editorOwner.focus()
  else document.getElementById('tab-'+tab.value)?.focus()
  editorOwner=null
}
async function saveProject() {
  if (saving.value) return
  saving.value = true; editorError.value = ''
  try {
    const keys=custom.value.map(x => x.name.trim())
    if(keys.some(x => !x) || new Set(keys).size !== keys.length) throw Error('自定义字段名不能为空或重复。')
    const {id,items=[]}=editing.value && project.value ? project.value : {}
    const body=Object.fromEntries(baseFields.map(([key]) => [key,String(draft.value[key] ?? '').trim()]))
    body.fields=Object.fromEntries(custom.value.map((entry,i) => [keys[i],String(entry.value ?? '')]))
    body.items=items
    const data=await api(id?'/api/projects/'+encodeURIComponent(id):'/api/projects',body,id?'PUT':'POST')
    showEditor.value=false
    await loadList()
    detailController?.abort();detailController=null;detailBusy.value=false
    project.value=data.project
    if(!id) tab.value='project'
    notice(id?'项目档案已更新。':'项目已创建。')
  } catch(e) {
    editorError.value=errText(e)
    await nextTick()
    document.getElementById('project-editor-error')?.focus()
  } finally { saving.value=false }
}
const rules = {
  name:[{required:true,whitespace:true,message:'请填写项目名称。'}],
  code:[{required:true,whitespace:true,message:'请填写项目编号。'}],
}
async function submitEditor() {
  try { await formRef.value.validate() }
  catch (e) { if (e?.errorFields?.[0]?.name?.[0]) document.getElementById('project-edit-'+e.errorFields[0].name[0])?.focus(); return }
  await saveProject()
}
onMounted(async () => {
  narrowViewport.addEventListener('change',onViewportChange)
  document.addEventListener('keydown',keepIndexFocus,true)
  try {
    await loadList()
    if (!project.value && results.value[0]) await loadProject(results.value[0].id)
  } finally { booting.value=false }
})
onBeforeUnmount(() => { clearTimeout(timer);listController?.abort();detailController?.abort();narrowViewport.removeEventListener('change',onViewportChange);document.removeEventListener('keydown',keepIndexFocus,true) })
</script>

<template>
  <ConfigProvider :theme="antTheme" :locale="zhCN" :auto-insert-space-in-button="false" :csp="{ nonce }">
    <a class="skip" href="#main" :inert="indexOpen">跳至主要内容</a>
    <header class="mast" :inert="indexOpen">
      <div class="mast-inner">
        <div class="brand"><b>Promaga</b><span>项目资料台</span></div>
        <span v-if="!compactIndex" class="local-label">本机离线工作区</span>
        <Button v-else id="project-index-trigger" aria-haspopup="dialog" :aria-expanded="indexOpen" @click="showIndex">项目索引</Button>
      </div>
    </header>
    <div class="layout">
      <component :is="compactIndex ? Drawer : 'aside'" v-bind="compactIndex ? {
          open:indexOpen, placement:'left', closable:false, width:'min(340px, 100vw)',
          rootClassName:'project-index-drawer', onClose: () => hideIndex(), onAfterOpenChange:afterIndexChange,
        } : { 'aria-label':'项目列表', class:'workspace-index' }">
        <div id="project-index" :role="compactIndex ? 'dialog' : undefined"
             :aria-modal="compactIndex ? 'true' : undefined" :aria-labelledby="compactIndex ? 'project-index-heading' : undefined">
        <div class="aside-head">
          <h2 id="project-index-heading">项目索引</h2>
          <div class="project-index-actions">
            <Button id="new-project" @click="createFromIndex">新建</Button>
            <Button v-if="compactIndex" type="text" aria-label="关闭项目索引" @click="hideIndex()">关闭</Button>
          </div>
        </div>
        <div class="collection-filters project-filters">
          <label class="field" for="filter"><span>搜索项目</span><Input id="filter" v-model:value="search" type="search" :maxlength="120" placeholder="名称、编号、甲乙方或客户" /></label>
          <div class="field"><label for="project-status">项目状态</label><Select id="project-status" v-model:value="statusFilter" :options="filterChoices" /></div>
        </div>
        <nav id="projects" aria-label="项目" :aria-busy="listBusy">
          <button v-for="p in results" :key="p.id" class="project-link" :data-project="p.id" type="button" :aria-current="String(project?.id===p.id)" @click="selectProject(p.id)">
            <span class="project-name">{{ p.name }}</span>
            <small>{{ projectLabel(p) }}</small>
          </button>
          <p v-if="!listBusy && !listError && !results.length" class="empty">{{search || statusFilter ? '没有符合条件的项目。' : '这里还没有项目。'}}</p>
        </nav>
        <div class="collection-page sidebar-pagination">
          <span class="collection-status" role="status">{{listBusy ? '正在读取…' : listError || (pager.total ? '第 '+pager.page+' / '+pages+' 页 · 共 '+pager.total+' 条' : '共 0 条')}}</span>
          <Button v-if="listError" size="small" @click="loadList(pager.page)">重试</Button>
          <template v-else>
            <Button size="small" :disabled="listBusy || pager.page<=1" @click="loadList(pager.page-1)">上一页</Button>
            <Button size="small" :disabled="listBusy || pager.page>=pages" @click="loadList(pager.page+1)">下一页</Button>
          </template>
        </div>
        </div>
      </component>
      <main id="main" tabindex="-1" :inert="indexOpen" :aria-busy="detailBusy || booting">
        <Alert v-if="noticeState" class="workspace-message" :type="noticeState.error?'error':'success'" :message="noticeState.message" show-icon role="status" aria-live="polite" />
        <div v-if="booting" class="initial-loading" role="status"><Spin size="small" /> 正在读取项目…</div>
        <section v-else-if="!project" class="empty-stage">
          <h1>项目资料与模板直出</h1>
          <p>每个项目集中保存设备、服务和材料。用自己的 Word 或 Excel 模板生成归档文件。</p>
          <Button type="primary" @click="editProject(null)">创建项目</Button>
        </section>
        <template v-else>
          <header class="project-heading">
            <h1>{{project.name}}</h1>
            <div class="project-meta"><span v-if="project.code" class="project-code">{{project.code}}</span><span class="project-state">{{statusLabels[project.status] || project.status}}</span></div>
          </header>
          <div class="tabs" role="tablist" aria-label="项目功能">
            <button v-for="([key,label],index) in tabs" :id="'tab-'+key" :key="key" type="button" role="tab" :aria-selected="String(tab===key)" :tabindex="tab===key?0:-1" aria-controls="work-panel" @click="changeTab(key)" @keydown="handleTabKeys($event,index)">{{label}}</button>
          </div>
          <div id="work-panel" role="tabpanel" :aria-labelledby="'tab-'+tab" tabindex="0">
            <template v-if="tab==='project'">
              <section class="panel">
                <div class="toolbar"><h2>项目档案</h2><Button type="primary" @click="editProject(project)">编辑基础信息</Button></div>
                <dl class="definition-sheet">
                  <div v-for="[key,label] in selectedFields" :key="key" class="definition-row">
                    <dt>{{label}}</dt><dd :class="{numeric:['amount','date'].includes(key)}">{{project[key] || '—'}}</dd>
                  </div>
                </dl>
                <div class="project-notes"><h3>备注</h3><p :class="{empty:!project.notes}">{{project.notes || '尚无备注。'}}</p></div>
              </section>
              <section class="panel">
                <div class="toolbar"><h2>自定义字段</h2><Button @click="editProject(project,true)">添加自定义字段</Button></div>
                <dl v-if="customFields.length" class="definition-sheet">
                  <div v-for="[key,value] in customFields" :key="key" class="definition-row"><dt><code v-text="'{{'+key+'}}'" /></dt><dd>{{value || '—'}}</dd></div>
                </dl>
                <p v-else class="empty">可以添加交付地点、保修期等字段，供模板绑定使用。</p>
              </section>
            </template>
            <OfficeView v-else-if="officeActive" :key="project.id" v-model:template-id="templateId" :project="project" :tab="tab" @notice="notice" @change-tab="changeTab" />
            <LedgerViews v-else :key="project.id" :project="project" :tab="tab" @reload-project="reloadProject" @notice="notice" />
          </div>
        </template>
      </main>
    </div>

    <Modal
      :open="showEditor" :title="editing?'编辑项目档案':'新建项目'" :width="690"
      :mask-closable="false" :closable="!saving" :keyboard="!saving" :focus-trigger-after-close="false"
      class="promaga-modal" @cancel="closeEditor" :after-close="restoreEditorFocus"
    >
      <Form v-if="showEditor" ref="formRef" :model="draft" :rules="rules" layout="vertical" class="project-editor" @finish="saveProject">
        <div class="project-edit-grid">
          <FormItem v-for="[key,label] in baseFields" :key="key" :name="key" :label="label" :html-for="'project-edit-'+key" :class="{wide:key==='notes'}">
            <Select v-if="key==='status'" :id="'project-edit-'+key" v-model:value="draft[key]" :options="stateChoices" />
            <Input.TextArea v-else-if="key==='notes'" :id="'project-edit-'+key" v-model:value="draft[key]" :maxlength="2000" :auto-size="{minRows:3,maxRows:5}" />
            <Input v-else :id="'project-edit-'+key" v-model:value="draft[key]" :type="key==='date'?'date':'text'" :inputmode="key==='amount'?'decimal':undefined" :maxlength="160" />
          </FormItem>
        </div>
        <section class="project-editor-custom" aria-label="自定义字段">
          <h3>自定义字段</h3>
          <p class="help">名称保存后可供模板绑定使用，不可重复。</p>
          <div v-for="(item,index) in custom" :key="item.id" class="project-custom-row">
            <FormItem :label="'字段名 '+(index+1)" :html-for="'project-field-'+item.id">
              <Input :id="'project-field-'+item.id" v-model:value="item.name" :maxlength="64" required />
            </FormItem>
            <FormItem :label="'字段值 '+(index+1)" :html-for="'project-field-value-'+item.id">
              <Input :id="'project-field-value-'+item.id" v-model:value="item.value" :maxlength="2000" />
            </FormItem>
            <Button type="link" danger :aria-label="'移除字段 '+(index+1)" @click="custom.splice(index,1)">移除</Button>
          </div>
          <Button @click="addField('','',true)">添加字段</Button>
        </section>
      </Form>
      <Alert v-if="editorError" id="project-editor-error" class="editor-error" type="error" :message="editorError" show-icon role="alert" tabindex="-1" />
      <template #footer>
        <Button :disabled="saving" @click="closeEditor">取消</Button>
        <Button type="primary" :loading="saving" @click="submitEditor">保存</Button>
      </template>
    </Modal>
  </ConfigProvider>
</template>
