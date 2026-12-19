<script setup>
import { computed, defineAsyncComponent, h, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Alert, Button, ConfigProvider, Form, FormItem, Input, Modal, Select, Spin } from 'ant-design-vue'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import { api, baseFields, extraProjectFields, projectDirections, startupFields, statusLabels, tabLabels } from './shared.js'
import { AppstoreOutlined, InboxOutlined, CheckSquareOutlined, FolderOpenOutlined,
  FileTextOutlined, CloudDownloadOutlined, RightOutlined, LaptopOutlined,
  PlusOutlined, EditOutlined, SearchOutlined, FolderOutlined, DownOutlined } from '@ant-design/icons-vue'
import ProjectArt from './ProjectArt.vue'
import './shell.css'

const icons = { project: AppstoreOutlined, items: InboxOutlined, tasks: CheckSquareOutlined,
  materials: FolderOpenOutlined, templates: FileTextOutlined, outputs: CloudDownloadOutlined }
const shortcuts = ['tasks','materials','templates','outputs']
const indexOpen = ref(false)
const indexToggle = ref()
const indexPanel = ref()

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
    colorPrimary: '#087e60', colorError: '#b32d38', colorText: '#182e32', colorTextSecondary: '#566b72',
    colorLink: '#08765c', colorLinkHover: '#045442', colorLinkActive: '#045442',
    colorBgContainer: '#ffffff', colorBgElevated: '#ffffff', colorBorder: '#c8d5d7', colorSplit: '#e3eaeb',
    borderRadius: 7, controlHeight: 38, fontSize: 14,
    fontFamily: 'system-ui, "Microsoft YaHei", "PingFang SC", sans-serif',
  },
  components: {
    Button: { primaryShadow: 'none', defaultShadow: 'none', dangerShadow: 'none' },
    Modal: { contentBg: '#ffffff', headerBg: '#ffffff', footerBg: '#ffffff' },
    Table: { headerBg: '#e8f7f2', rowHoverBg: '#e8f7f2', headerSplitColor: '#e3eaeb' },
  },
}
const tabs = Object.entries(tabLabels)
const stateChoices = Object.entries(statusLabels).map(([value,label]) => ({ value,label }))
const directionChoices = Object.entries(projectDirections).map(([value,label]) => ({ value,label }))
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
const displayedFields = baseFields.filter(([key]) => !['name','code','status','notes'].includes(key))
const numericProjectFields = new Set(['amount','order_amount','tax_rate','date'])
const customFields = computed(() => Object.entries(project.value?.fields ?? {}))
const showEditor = ref(false)
const editing = ref(false)
const saving = ref(false)
const editorError = ref('')
const formRef = ref()
const optionalDetails = ref()
const showOptional = ref(false)
const draft = ref({})
const custom = ref([])
const focusCustom = ref(false)
let editorOwner, editorProjectId, nextCustomId = 0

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
function canCollapseIndex() {
  return Boolean(indexOpen.value && indexToggle.value?.getClientRects().length)
}
async function selectProject(id) {
  if (!(await loadProject(id)) || !canCollapseIndex()) return
  // Keep the mobile index and its focused row usable until the new project is read.
  const restoreFocus = indexPanel.value?.contains(document.activeElement)
  indexOpen.value = false
  if (restoreFocus) {
    await nextTick()
    document.getElementById('tab-project')?.focus({preventScroll:true})
  }
}
function closeIndexOnEscape(event) {
  if (event.defaultPrevented || !canCollapseIndex() ||
      event.target?.closest('[role="combobox"][aria-expanded="true"]')) return
  event.preventDefault()
  indexOpen.value = false
  indexToggle.value?.focus({preventScroll:true})
}
async function reloadProject(saved) {
  if (saved) {
    // The PUT response already contains the committed project. Do not let
    // an older edit replace a project the user is now switching to.
    if (!detailBusy.value && saved.id === project.value?.id) project.value = saved
    return
  }
  if (project.value?.id) await loadProject(project.value.id,{keepTab:true})
}
async function changeTab(key,{focus=false}={}) {
  if (!tabs.some(([id]) => id === key)) return
  tab.value = key; notice('')
  if (focus) { await nextTick(); document.getElementById('tab-'+key)?.focus() }
}
function handleTabKeys(event,index) {
  const n=tabs.length
  const next=({ArrowUp:(index+n-1)%n,ArrowDown:(index+1)%n,ArrowLeft:(index+n-1)%n,ArrowRight:(index+1)%n,Home:0,End:n-1})[event.key]
  if (next===undefined) return
  event.preventDefault(); void changeTab(tabs[next][0],{focus:true})
}
function projectLabel(p) {
  return [p.code,statusLabels[p.status] ?? p.status].filter(Boolean).join(' · ')
}
function displayField(p,key) {
  const value=p[key]
  if (value == null || value === '') return '—'
  if (key === 'direction') return projectDirections[value] ?? '—'
  if (key === 'tax_rate') return String(value) + '%'
  return value
}
function addField(name='', value='', focus=false) {
  const id=nextCustomId++
  custom.value.push({id,name,value})
  if(focus) void nextTick(() => document.getElementById('project-field-'+id)?.focus())
}
function editProject(p,customOnly=false) {
  editorOwner = document.activeElement
  editorProjectId = p?.id ?? null
  editing.value = Boolean(p); editorError.value = ''
  showOptional.value = Boolean(p)
  draft.value = Object.fromEntries(baseFields.map(([key]) => [key,p?.[key] ?? (key==='status'?'planning':'')]))
  if (!draft.value.direction) draft.value.direction = undefined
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
    const id=editorProjectId
    if (id && project.value?.id !== id) {
      throw Error('当前项目已切换，未保存这份草稿。请关闭窗口并在要修改的项目中重新打开编辑。')
    }
    if (id && detailBusy.value) {
      throw Error('项目仍在读取，请等当前项目切换完成后再保存。')
    }
    const items=id ? (project.value.items ?? []) : []
    const body=Object.fromEntries(baseFields.map(([key]) => {
      const value = String(draft.value[key] ?? '')
      return [key,key==='notes' ? value : value.trim()]
    }))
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
const startupRequired = computed(() => !editing.value || Boolean(draft.value.direction))
function validateDecimal(test, message) {
  return { validator: (_rule, raw) => {
    const value=String(raw ?? '').trim()
    return !value || test(value) ? Promise.resolve() : Promise.reject(Error(message))
  }}
}
const rules = computed(() => {
  const table={}
  for (const [key,label] of startupFields) {
    if (key==='name' || startupRequired.value) table[key]=[{
      required:true, whitespace:true, message:key==='direction'?'请选择项目方向。':'请填写'+label+'。',
    }]
  }
  if (editing.value) table.code=[{required:true,whitespace:true,message:'请填写项目编号。'}]
  table.order_amount=[...(table.order_amount ?? []),validateDecimal(v => /^\d{1,12}(?:\.\d{1,2})?$/.test(v),'请输入非负订单金额，最多 12 位整数和 2 位小数。')]
  table.tax_rate=[...(table.tax_rate ?? []),validateDecimal(v => /^\d{1,12}(?:\.\d{1,4})?$/.test(v) && Number(v)<=100,'请输入 0–100 的百分数，最多 4 位小数。')]
  return table
})
async function focusInvalid(error) {
  const key=error?.errorFields?.[0]?.name?.[0]
  if (!key) return
  if (extraProjectFields.some(([field]) => field===key) && optionalDetails.value) optionalDetails.value.open=true
  await nextTick()
  document.getElementById('project-edit-'+key)?.focus()
}
async function submitEditor() {
  if (!formRef.value || saving.value) return
  try { await formRef.value.validate() }
  catch (error) { await focusInvalid(error); return }
  await saveProject()
}
onMounted(async () => {
  try {
    await loadList()
    if (!project.value && results.value[0]) await loadProject(results.value[0].id)
  } finally { booting.value=false }
})
onBeforeUnmount(() => { clearTimeout(timer);listController?.abort();detailController?.abort() })
</script>

<template>
  <ConfigProvider :theme="antTheme" :locale="zhCN" :auto-insert-space-in-button="false" :csp="{ nonce }">
    <a class="skip" href="#main">跳至主要内容</a>
    <header class="mast">
      <div class="mast-inner">
        <div class="brand">
          <svg aria-hidden="true" width="34" height="36" viewBox="0 0 34 36">
            <path fill="#11ae82" d="M2 9 17 1l15 8-15 9z"/>
            <path fill="#05795b" d="M2 13l13 7v15L2 28z"/>
            <path fill="#36c99d" d="M19 20l13-7v9l-13 7z"/>
          </svg>
          <b>Promaga</b>
        </div>
        <div class="crumb">项目工作台 <RightOutlined aria-hidden="true" /> <strong>{{project ? tabLabels[tab] : '项目索引'}}</strong></div>
        <span class="local-label"><LaptopOutlined aria-hidden="true" /> 本机工作区</span>
        <Button id="new-project" type="primary" @click="editProject(null)"><PlusOutlined aria-hidden="true" />新建项目</Button>
      </div>
    </header>
    <div class="layout">
      <aside aria-label="项目列表">
        <div v-if="project" class="nav-title">工作台</div>
        <div v-if="project" class="tabs" role="tablist" aria-label="项目功能">
          <button v-for="([key,label],index) in tabs" :id="'tab-'+key" :key="key" type="button" role="tab" :aria-selected="String(tab===key)" :tabindex="tab===key?0:-1" aria-controls="work-panel" @click="changeTab(key)" @keydown="handleTabKeys($event,index)"><component :is="icons[key]" aria-hidden="true" />{{label}}</button>
        </div>
        <button type="button" v-if="project" ref="indexToggle" class="index-toggle" :aria-expanded="indexOpen" aria-controls="index" @click="indexOpen=!indexOpen">
          <FolderOutlined aria-hidden="true" /> 切换项目 <DownOutlined aria-hidden="true" />
        </button>
        <div id="index" ref="indexPanel" :class="{expanded:indexOpen || !project}" @keydown.esc="closeIndexOnEscape">
          <div class="aside-head"><h2>项目索引</h2><span>{{pager.total}}</span></div>
          <div class="collection-filters project-filters">
            <label class="field" for="filter"><span>搜索项目</span><Input id="filter" v-model:value="search" type="search" :maxlength="120" placeholder="名称、编号或客户"><template #prefix><SearchOutlined aria-hidden="true" /></template></Input></label>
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
      </aside>
      <main id="main" tabindex="-1" :aria-busy="detailBusy || booting">
        <Alert v-if="noticeState" class="workspace-message" :type="noticeState.error?'error':'success'" :message="noticeState.message" show-icon role="status" aria-live="polite" />
        <div v-if="booting" class="initial-loading" role="status"><Spin size="small" /> 正在读取项目…</div>
        <section v-else-if="!project" class="empty-stage">
          <ProjectArt /><h1>项目资料与模板直出</h1>
          <p>每个项目集中保存设备、服务、待办和材料。用自己的 Word 或 Excel 模板生成归档文件。</p>
          <Button type="primary" @click="editProject(null)">创建项目</Button>
        </section>
        <template v-else>
          <header class="project-heading">
            <ProjectArt /><h1>{{project.name}}</h1>
            <div class="project-meta"><span v-if="project.code" class="project-code">项目编号　{{project.code}}</span><span :data-status="project.status" class="project-state">{{statusLabels[project.status] || project.status}}</span></div>
          </header>
          <div id="work-panel" role="tabpanel" :aria-labelledby="'tab-'+tab" tabindex="0">
            <template v-if="tab==='project'">
              <section class="panel quick">
                <h2>快捷入口</h2>
                <div class="quick-links">
                  <button v-for="key in shortcuts" :key="key" type="button" :class="key" @click="changeTab(key,{focus:true})">
                    <component :is="icons[key]" aria-hidden="true" />
                    {{key==='tasks' ? '项目待办' : tabLabels[key]}}
                    <RightOutlined aria-hidden="true" />
                  </button>
                </div>
              </section>
              <section class="panel">
                <div class="toolbar"><h2>项目档案</h2><Button type="primary" @click="editProject(project)"><EditOutlined aria-hidden="true" />编辑基础信息</Button></div>
                <dl class="definition-sheet">
                  <div v-for="[key,label] in displayedFields" :key="key" class="definition-row">
                    <dt>{{key==='tax_rate'?'订单税率':label}}</dt><dd :class="{numeric:numericProjectFields.has(key)}">{{displayField(project,key)}}</dd>
                  </div>
                </dl>
                <div class="project-notes"><h3>备注</h3><p :class="{empty:!project.notes}">{{project.notes || '尚无备注。'}}</p></div>
              </section>
              <section class="panel">
                <div class="toolbar"><h2>自定义字段</h2><Button @click="editProject(project,true)"><PlusOutlined aria-hidden="true" />添加自定义字段</Button></div>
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
      <Form v-if="showEditor" ref="formRef" :model="draft" :rules="rules" layout="vertical" class="project-editor"
        @finish="saveProject" @finish-failed="focusInvalid">
        <section aria-labelledby="startup-form-title">
          <h3 id="startup-form-title" class="startup-form-heading">项目启动资料</h3>
          <p v-if="editing && !startupRequired" class="help startup-form-help">旧项目可保留已有资料；选择项目方向后需补齐启动资料。</p>
          <div class="project-edit-grid">
            <FormItem v-for="[key,label] in startupFields" :key="key" :name="key" :label="label" :html-for="'project-edit-'+key"
              :extra="key==='tax_rate'?'填写 0–100，例如 13 表示 13%。':key==='order_amount'?'按订单录入，不自动计算含税金额。':undefined">
              <Select v-if="key==='direction'" id="project-edit-direction" aria-label="项目方向" v-model:value="draft.direction"
                :options="directionChoices" :virtual="false" placeholder="请选择方向" />
              <Input v-else :id="'project-edit-'+key" v-model:value="draft[key]"
                :inputmode="['order_amount','tax_rate'].includes(key)?'decimal':undefined"
                :maxlength="['order_amount','tax_rate'].includes(key)?20:160" />
            </FormItem>
          </div>
        </section>
        <details ref="optionalDetails" class="project-optional" :open="showOptional" @toggle="showOptional=$event.target.open">
          <summary>{{editing?'更多项目资料':'更多项目资料（选填）'}}</summary>
          <div class="project-edit-grid optional-grid">
            <FormItem v-for="[key,label] in extraProjectFields" :key="key" :name="key" :label="label" :html-for="'project-edit-'+key"
              :class="{wide:key==='notes'}" :extra="!editing && key==='code' ? '留空时自动生成。' : key==='amount' ? '保留原项目金额字段，与订单金额独立。' : undefined">
              <Select v-if="key==='status'" :id="'project-edit-'+key" v-model:value="draft[key]" :options="stateChoices" />
              <Input.TextArea v-else-if="key==='notes'" :id="'project-edit-'+key" v-model:value="draft[key]" :maxlength="3000" :auto-size="{minRows:3,maxRows:5}" />
              <Input v-else :id="'project-edit-'+key" v-model:value="draft[key]" :type="key==='date'?'date':'text'"
                :inputmode="key==='amount'?'decimal':undefined" :maxlength="160" />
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
        </details>
      </Form>
      <Alert v-if="editorError" id="project-editor-error" class="editor-error" type="error" :message="editorError" show-icon role="alert" tabindex="-1" />
      <template #footer>
        <Button :disabled="saving" @click="closeEditor">取消</Button>
        <Button type="primary" :loading="saving" @click="submitEditor">保存</Button>
      </template>
    </Modal>
  </ConfigProvider>
</template>

<style scoped>
.startup-form-heading { margin: 0 0 9px }
.startup-form-help { margin: 0 0 10px }
.project-optional { padding-block-start: 10px; border-block-start: 1px solid var(--line) }
.project-optional > summary { cursor: pointer; color: inherit; font-weight: 600 }
.optional-grid { padding-block-start: 12px }
</style>
