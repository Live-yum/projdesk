<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { Alert, Button, Checkbox, Empty, Form, Input, InputNumber, Modal, Pagination, Select, Table } from 'ant-design-vue';
import { api, encodeFile, checkedFile, baseFields, formatDate, kindTitle } from './shared.js';

const props = defineProps({
  project: { type: Object, required: true },
  tab: { type: String, required: true },
  templateId: { type: String, default: '' },
});
const emit = defineEmits(['update:templateId', 'notice', 'change-tab']);
const FormItem = Form.Item;
const pathPart = encodeURIComponent;
const querySize = 20;
const bindingsPerPage = 12;
const opts = pairs => pairs.map(([value, label]) => ({ value, label }));
const bindingModes = opts([
  ['field', '读取项目字段'], ['fixed', '固定文字'], ['blank', '留空手写'], ['signature', 'PNG 签名图片'],
]);
const groups = opts([
  ['project', '项目字段'], ['equipment', '设备明细'], ['service', '服务明细'], ['items', '全部明细'],
]);
const rowFields = opts([
  ['name', '名称'], ['spec', '规格'], ['quantity', '数量'], ['unit', '单位'], ['unit_price', '单价'], ['notes', '备注'],
]);
const derivedFields = [
  ['equipment_count', '设备条目数'], ['service_count', '服务条目数'], ['items_count', '全部条目数'],
  ['equipment_total', '设备金额合计'], ['service_total', '服务金额合计'], ['items_total', '全部金额合计'],
  ['equipment_summary', '设备明细摘要'], ['service_summary', '服务明细摘要'], ['items_summary', '全部明细摘要'],
];
const itemSource = /^(equipment|service|items)\.([1-9]\d?|1\d\d|200)\.(name|spec|quantity|unit|unit_price|notes)$/;
const titles = [
  { title: '文件名', key: 'name', dataIndex: 'name' },
  { title: '来源', key: 'source', width: '20%' },
  { title: '生成时间', key: 'time', width: '20%' },
  { title: '操作', key: 'actions', width: '25%' },
];
const kindOptions = opts([['', '全部格式'], ['docx', 'Word · DOCX'], ['xlsx', 'Excel · XLSX']]);

const templates = ref([]);
const libraryLoading = ref(false);
const libraryError = ref('');
const selected = computed(() => templates.value.find(t => t.id === props.templateId) ?? templates.value[0]);
const templateOptions = computed(() => {
  const byName = new Map();
  for (const t of templates.value) {
    if (!byName.has(t.name)) byName.set(t.name, []);
    byName.get(t.name).push(t.id);
  }
  return templates.value.map(t => {
    const ids = byName.get(t.name);
    let suffixLength = 8;
    while (suffixLength < t.id.length && ids.some(id => id !== t.id && id.slice(-suffixLength) === t.id.slice(-suffixLength))) suffixLength++;
    const suffix = ids.length > 1 ? ' · ' + t.id.slice(-suffixLength) : '';
    return { value: t.id, label: t.name + ' · ' + kindTitle(t.kind) + suffix };
  });
});
const generationTemplateId = ref();
const generationTemplate = computed(() => templates.value.find(t => t.id === generationTemplateId.value));
function chooseGenerationTemplate(id) {
  if (generating.value || !templates.value.some(t => t.id === id)) return;
  generationTemplateId.value = id;
  setTemplate(id);
}
function generateFromSelected() {
  const t = selected.value;
  if (!t) return;
  chooseGenerationTemplate(t.id);
  emit('change-tab', 'outputs');
}
const draft = ref([]);
const bindingPage = ref(1);
const visibleMarkers = computed(() => {
  const start = (bindingPage.value - 1) * bindingsPerPage;
  return draft.value.slice(start, start + bindingsPerPage).map((marker, index) => ({ marker, i: start + index }));
});
const saving = ref(false);
const bindError = ref('');
const markerControls = new Map();
let libraryReq;
let alive = true;

const uploadOpen = ref(false);
const uploading = ref(false);
const uploadError = ref('');
const uploadLimit = 10;
const uploadQueue = ref([]);
const uploadRan = ref(false);
const uploadStatus = {
  pending: '等待上传', uploading: '上传中', succeeded: '已导入', failed: '失败', uncertain: '结果未确认',
};
const retryItems = computed(() => uploadQueue.value.filter(item => ['pending', 'failed'].includes(item.status)));
const uploadCounts = computed(() => {
  const counts = { succeeded: 0, failed: 0, uncertain: 0 };
  for (const item of uploadQueue.value) if (Object.hasOwn(counts, item.status)) counts[item.status]++;
  return counts;
});
const uploadSummary = computed(() => {
  const counts = uploadCounts.value;
  const parts = ['已导入 ' + counts.succeeded + ' 份', '失败 ' + counts.failed + ' 份'];
  if (counts.uncertain) parts.push('结果未确认 ' + counts.uncertain + ' 份');
  return parts.join('，') + '。';
});
const fileInput = ref(null);
const uploadToggle = ref(null);
let uploadProject;
let uploadSequence = 0;
const openUpload = () => {
  uploadProject = props.project.id;
  uploadSequence++;
  uploadError.value = '';
  uploadQueue.value = [];
  uploadRan.value = false;
  uploadOpen.value = true;
};
watch(uploadOpen, async open => {
  if (!open) return;
  await nextTick();
  fileInput.value?.focus();
}, { flush: 'post' });
function restoreUploadFocus() {
  nextTick(() => uploadToggle.value?.$el?.focus());
}
function replaceFailedSingle() {
  if (uploading.value || uploadQueue.value.length !== 1 || uploadQueue.value[0].status !== 'failed') return;
  uploadQueue.value = [];
  uploadRan.value = false;
  uploadError.value = '';
  nextTick(() => fileInput.value?.focus());
}
function cancelUpload() {
  if (!uploading.value) uploadOpen.value = false;
}

const projectRefs = computed(() => {
  const choices = new Map([...baseFields, ...derivedFields]);
  for (const k of Object.keys(props.project.fields || {})) choices.set('fields.' + k, '自定义 · ' + k);
  for (const binding of Object.values(selected.value?.bindings || {})) {
    if (binding.kind === 'field' && binding.source && !itemSource.test(binding.source) && !choices.has(binding.source)) {
      choices.set(binding.source, '已保存 · ' + binding.source);
    }
  }
  return opts([...choices]);
});
const counts = computed(() => {
  const items = props.project.items || [];
  const values = { equipment: 0, service: 0, items: items.length };
  for (const item of items) if (item.type === 'equipment' || item.type === 'service') values[item.type]++;
  return values;
});
const bindingFor = (template, key) => template?.bindings && Object.hasOwn(template.bindings, key) ? template.bindings[key] : undefined;
const missing = computed(() => (generationTemplate.value?.markers || []).filter(m => !bindingFor(generationTemplate.value, m.key)).map(m => m.key));
const signatureKeys = computed(() => Object.entries(generationTemplate.value?.bindings || {})
  .filter(([, b]) => b.kind === 'signature').map(([k]) => k));

function setTemplate(id) {
  emit('update:templateId', id || '');
}
async function loadTemplates() {
  libraryReq?.abort();
  const request = new AbortController();
  libraryReq = request;
  libraryLoading.value = true;
  libraryError.value = '';
  try {
    const res = await api('/api/templates', undefined, 'GET', request.signal);
    if (!alive || request.signal.aborted) return;
    templates.value = res.templates;
    if (!templates.value.some(t => t.id === props.templateId)) setTemplate(templates.value[0]?.id);
  } catch (e) {
    if (!request.signal.aborted && alive) libraryError.value = e.message;
  } finally {
    if (libraryReq === request) libraryLoading.value = false;
  }
}
function switchTemplate(id) {
  if (!saving.value && !generating.value) setTemplate(id);
}
function replaceTemplate(template) {
  templates.value = [template, ...templates.value.filter(t => t.id !== template.id)];
}
function makeMarker(marker, bound) {
  const alias = baseFields.find(([, label]) => label === marker.key)?.[0];
  const source = bound?.source || alias || '';
  const parsed = itemSource.exec(source);
  return {
    ...marker, kind: bound?.kind || (alias ? 'field' : undefined),
    group: parsed?.[1] || 'project', source: parsed ? undefined : source || undefined,
    fixed: bound?.value ?? '', error: '',
    rows: {
      equipment: { index: 1, field: 'name' },
      service: { index: 1, field: 'name' },
      items: { index: 1, field: 'name' },
      ...(parsed ? { [parsed[1]]: { index: Number(parsed[2]), field: parsed[3] } } : {}),
    },
  };
}
watch(selected, (t, previous) => {
  if (previous?.id !== t?.id) bindingPage.value = 1;
  markerControls.clear();
  draft.value = (t?.markers || []).map(m => makeMarker(m, bindingFor(t, m.key)));
  bindError.value = '';
}, { immediate: true });

function pickUploadFiles(event) {
  const list = Array.from(event.target.files || []);
  // Remember the explicit selection outside the file input; retry acts on queue status,
  // and selecting the same name later is possible even after a rejected selection.
  event.target.value = '';
  if (!list.length) return;
  uploadError.value = '';
  if (list.length > uploadLimit) {
    uploadError.value = '每次最多选择 ' + uploadLimit + ' 份模板。请重新选择文件。';
    return;
  }
  if (uploadRan.value) {
    uploadError.value = '请先完成当前批次，再打开模板上传以选择新文件。';
    return;
  }
  uploadQueue.value = list.map((file, index) => ({
    file, name: file.name, key: index + 1, status: 'pending', detail: '',
  }));
}
async function uploadTemplate(file) {
  const body = { name: file.name, data: await encodeFile(file) };
  let response;
  try {
    response = await fetch('/api/templates', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Promaga': '1' },
      body: JSON.stringify(body),
    });
  } catch {
    // A lost reply cannot prove a create didn't commit. Never replay it automatically.
    throw Object.assign(Error('连接中断。请先在模板库确认是否已导入，不自动重试这一份。'), { uncertain: true });
  }
  const json = await response.json().catch(() => null);
  if (!response.ok && response.status >= 400 && response.status < 500 && typeof json?.error === 'string') throw Error(json.error);
  if (!response.ok || !json?.template?.id) {
    throw Object.assign(Error('服务未确认上传结果。请先在模板库核对，不自动重试这一份。'), { uncertain: true });
  }
  return json.template;
}
async function submitUpload() {
  if (uploading.value) return;
  if (!retryItems.value.length) {
    if (!uploadRan.value) uploadError.value = '请选择至少一份模板。';
    return;
  }
  const sequence = uploadSequence;
  const batch = retryItems.value.slice();
  const single = uploadQueue.value.length === 1;
  let selectedUpload;
  uploading.value = true;
  uploadRan.value = true;
  uploadError.value = '';
  try {
    for (const item of batch) {
      if (!alive || sequence !== uploadSequence || props.project.id !== uploadProject || props.tab !== 'templates') return;
      item.status = 'uploading';
      item.detail = '';
      try {
        const file = checkedFile(item.file, 12);
        if (!/\.(?:docx|xlsx)$/i.test(file.name)) throw Error('只支持 .docx 和 .xlsx 模板。');
        const template = await uploadTemplate(file);
        if (!alive || sequence !== uploadSequence) return;
        item.status = 'succeeded';
        item.file = null;
        replaceTemplate(template);
        selectedUpload ??= template;
      } catch (e) {
        item.status = e?.uncertain ? 'uncertain' : 'failed';
        item.detail = e.message;
        if (e?.uncertain) item.file = null;
      }
    }
    if (!alive || sequence !== uploadSequence || props.project.id !== uploadProject || props.tab !== 'templates') return;
    if (selectedUpload) setTemplate(selectedUpload.id);
    if (single && selectedUpload) {
      uploadOpen.value = false;
      emit('notice', { message: '模板已存入本机库。' });
    }
  } finally {
    uploading.value = false;
  }
}
function markerRef(key, control, component) {
  const id = key + ':' + control;
  if (component) markerControls.set(id, component);
  else markerControls.delete(id);
}
async function saveBindings() {
  const t = selected.value;
  if (!t || saving.value || libraryLoading.value) return;
  bindError.value = '';
  const all = [];
  let first;
  for (const marker of draft.value) {
    marker.error = '';
    const result = { kind: marker.kind };
    if (!marker.kind) marker.error = '请选择绑定方式。';
    if (marker.kind === 'fixed') result.value = marker.fixed;
    if (marker.kind === 'field') {
      if (marker.group === 'project') {
        if (!marker.source) marker.error = '请选择读取字段。';
        result.source = marker.source;
      } else {
        const { index, field } = marker.rows[marker.group];
        if (!Number.isInteger(index) || index < 1 || index > 200) marker.error = '明细条目序号须为 1–200 的整数。';
        result.source = marker.group + '.' + index + '.' + field;
      }
    }
    if (marker.error && !first) first = marker;
    all.push([marker.key, result]);
  }
  if (first) {
    bindError.value = '请修正标记「' + first.key + '」的绑定设置。';
    bindingPage.value = Math.floor(draft.value.indexOf(first) / bindingsPerPage) + 1;
    await nextTick();
    const control = !first.kind ? 'mode' : first.group === 'project' ? 'field' : 'index';
    markerControls.get(first.key + ':' + control)?.focus?.();
    return;
  }
  saving.value = true;
  try {
    const { template } = await api('/api/templates/' + pathPart(t.id) + '/bindings', {
      expected_revision: t.revision, bindings: Object.fromEntries(all),
    }, 'PUT');
    if (!alive) return;
    replaceTemplate(template);
    emit('notice', { message: '模板绑定已保存。' });
  } catch (e) {
    if (alive) bindError.value = e.message;
  } finally {
    saving.value = false;
  }
}

const generating = ref(false);
const generationError = ref('');
const signatureConsent = ref(false);
const files = ref(Object.create(null));
const inputVersion = ref(0);
const generateProjectKey = computed(() => props.project.id + '/' + (generationTemplate.value?.id || '') + '/' + (generationTemplate.value?.revision || 0));
const directOutput = ref(null);
const directDownload = ref(null);
const currentDirectOutput = computed(() => directOutput.value?.scope === generateProjectKey.value && props.tab === 'outputs' ? directOutput.value : null);
let generationTurn = 0;
function resetSignatures() {
  signatureConsent.value = false;
  files.value = Object.create(null);
  inputVersion.value++;
}
watch([generateProjectKey, () => props.tab], () => {
  generationTurn++;
  resetSignatures();
  generationError.value = '';
  directOutput.value = null;
}, { flush: 'sync' });
watch(() => props.project.id, () => {
  generationTemplateId.value = undefined;
}, { flush: 'sync' });

const archiveRows = ref([]);
const archiveTotal = ref(0);
const archivePage = ref(1);
const archiveQuery = ref('');
const archiveKind = ref('');
const loadingArchive = ref(false);
const archiveError = ref('');
let archiveReq;
let archiveTimer;
let archiveSequence = 0;
function invalidateArchive() {
  clearTimeout(archiveTimer);
  archiveReq?.abort();
  archiveSequence++;
}
async function loadArchive(page = archivePage.value) {
  invalidateArchive();
  const sequence = archiveSequence;
  const request = new AbortController();
  archiveReq = request;
  const projectId = props.project.id;
  const qs = new URLSearchParams({ page: String(page), page_size: String(querySize) });
  const search = archiveQuery.value.trim();
  if (search) qs.set('q', search);
  if (archiveKind.value) qs.set('kind', archiveKind.value);
  loadingArchive.value = true;
  archiveError.value = '';
  try {
    const res = await api('/api/projects/' + pathPart(projectId) + '/outputs?' + qs, undefined, 'GET', request.signal);
    if (!alive || props.tab !== 'outputs' || props.project.id !== projectId || sequence !== archiveSequence) return;
    if (!Array.isArray(res.outputs) || !Number.isSafeInteger(res.total) || res.total < 0 || !Number.isSafeInteger(res.page) || res.page < 1) {
      throw Error('归档列表结果无效，请重试。');
    }
    const last = Math.max(1, Math.ceil(res.total / querySize));
    if (page > last && res.page === page) return loadArchive(last);
    archiveRows.value = res.outputs;
    archiveTotal.value = res.total;
    archivePage.value = res.page;
  } catch (e) {
    if (alive && sequence === archiveSequence && !request.signal.aborted) {
      archiveRows.value = [];
      archiveTotal.value = 0;
      archiveError.value = e.message;
    }
  } finally {
    if (alive && sequence === archiveSequence) loadingArchive.value = false;
  }
}
function queueArchive() {
  invalidateArchive();
  archivePage.value = 1;
  archiveRows.value = [];
  archiveTotal.value = 0;
  archiveError.value = '';
  loadingArchive.value = true;
  archiveTimer = setTimeout(() => loadArchive(1), 200);
}
watch(() => props.project.id, () => {
  archiveQuery.value = '';
  archiveKind.value = '';
  archivePage.value = 1;
  if (uploadOpen.value && props.project.id !== uploadProject && !uploading.value) cancelUpload();
});
watch([() => props.project.id, () => props.tab], () => {
  invalidateArchive();
  if (props.tab !== 'outputs') return;
  archiveRows.value = [];
  archiveTotal.value = 0;
  void loadArchive(1);
}, { immediate: true });

async function generate(event) {
  const template = generationTemplate.value;
  if (!template || missing.value.length || generating.value || libraryLoading.value || libraryError.value) return;
  const projectId = props.project.id;
  const scope = generateProjectKey.value;
  const turn = ++generationTurn;
  const initiator = event?.submitter || document.activeElement;
  const current = () => alive && props.tab === 'outputs' && turn === generationTurn && scope === generateProjectKey.value;
  generationError.value = '';
  directOutput.value = null;
  generating.value = true;
  try {
    const entries = [];
    for (const k of signatureKeys.value) {
      const file = files.value[k];
      if (!file?.size) continue;
      checkedFile(file, 2);
      if (!/\.png$/i.test(file.name)) throw Error('签名只接受 PNG 文件。');
      entries.push([k, file]);
    }
    const consent = signatureConsent.value;
    if (entries.length && !consent) throw Error('请确认你有权使用选中的签名图片。');
    const signatures = Object.fromEntries(await Promise.all(entries.map(async ([k, file]) =>
      [k, { name: file.name, data: await encodeFile(file) }])));
    if (!current()) return;
    const { output } = await api('/api/projects/' + pathPart(projectId) + '/generate', {
      template_id: template.id, signatures, signature_confirmed: consent,
    });
    if (!current()) return;
    resetSignatures();
    if (!/^[a-f0-9]{32}$/.test(output?.id || '') || typeof output?.name !== 'string' || !output.name ||
        output.kind !== template.kind) throw Error('系统没有返回可确认的文件。请在生成记录中核对，勿立即重复生成。');
    directOutput.value = { scope, id: output.id, name: output.name, projectName: props.project.name,
      templateLabel: templateOptions.value.find(t => t.value === template.id)?.label || template.name };
    emit('notice', { message: '文件已生成并归档：' + output.name });
    void loadArchive(1);
    await nextTick();
    if (current() && (document.activeElement === initiator || document.activeElement === document.body)) {
      directDownload.value?.$el?.focus();
    }
  } catch (e) {
    if (current()) generationError.value = e.message;
  } finally {
    generating.value = false;
  }
}

void loadTemplates();
onBeforeUnmount(() => {
  alive = false;
  libraryReq?.abort();
  invalidateArchive();
});
</script>

<template>
  <div class="office-view">
    <Alert v-if="libraryError" type="error" show-icon role="alert" message="未能读取模板库" :description="libraryError">
      <template #action><Button size="small" @click="loadTemplates">重试</Button></template>
    </Alert>

    <template v-if="tab === 'templates'">
      <section class="office-section" aria-labelledby="library-title">
        <header class="office-toolbar">
          <div><h2 id="library-title">模板库</h2><p class="office-note">在多个项目中复用同一份模板和绑定。</p></div>
          <Button ref="uploadToggle" :type="selected?.markers?.length ? 'default' : 'primary'" :disabled="libraryLoading || saving" @click="openUpload">上传模板</Button>
        </header>
        <div class="office-links">
          <Button type="link" href="/api/samples/docx">下载 Word 示例</Button>
          <Button type="link" href="/api/samples/xlsx">下载 Excel 示例</Button>
        </div>
        <p v-if="libraryLoading" role="status" class="office-note">正在读取模板…</p>
        <Form v-else-if="selected" layout="vertical">
          <FormItem label="当前模板" html-for="template-select">
            <Select id="template-select" aria-label="当前模板" :value="selected.id" :options="templateOptions"
              :disabled="saving || uploading" :virtual="false" @change="switchTemplate" />
          </FormItem>
        </Form>
        <Empty v-else-if="!libraryError" description="上传模板后即可识别标记、查看位置并设置绑定。" />
      </section>

      <section v-if="selected" class="office-section" aria-labelledby="marker-title">
        <header class="office-toolbar">
          <h2 id="marker-title">标记与绑定</h2><span class="office-note">{{ draft.length }} 个标记</span>
        </header>
        <Empty v-if="!draft.length" description="没有识别到标记。请在模板中输入形如 {{项目名称}} 的文字后重新上传。" />
        <Form v-else :key="selected.id" class="office-bindings" layout="vertical" @submit="saveBindings">
          <p class="office-note">无需填写的标记可设为「留空手写」。Excel 的签名标记请独占一个单元格。</p>
          <Alert v-if="bindError" class="office-alert" type="error" show-icon role="alert" :message="bindError">
            <template v-if="bindError.includes('另一标签页')" #action>
              <Button size="small" @click="loadTemplates">重新读取</Button>
            </template>
          </Alert>
          <div v-for="{ marker, i } in visibleMarkers" :key="marker.key" class="binding" role="group"
            :aria-labelledby="'marker-key-' + i">
            <div class="marker-place">
              <code :id="'marker-key-' + i" v-text="'{{' + marker.key + '}}'" />
              <details v-if="marker.locations?.length">
                <summary>查看位置（{{ marker.locations.length }}）</summary>
                <ul><li v-for="(location, n) in marker.locations" :key="n">{{ location }}</li></ul>
              </details>
            </div>
            <FormItem label="绑定方式" :html-for="'bind-mode-' + i"
              :validate-status="marker.error && !marker.kind ? 'error' : undefined"
              :help="marker.error && !marker.kind ? marker.error : undefined">
              <Select :id="'bind-mode-' + i" :ref="c => markerRef(marker.key, 'mode', c)" aria-label="绑定方式"
                v-model:value="marker.kind" :options="bindingModes" placeholder="请选择绑定方式"
                :disabled="saving" :virtual="false" @change="marker.error = ''" />
            </FormItem>
            <div class="binding-value">
              <template v-if="marker.kind === 'field'">
                <FormItem label="来源分组" :html-for="'bind-group-' + i">
                  <Select :id="'bind-group-' + i" aria-label="来源分组"
                    v-model:value="marker.group" :options="groups" :virtual="false" :disabled="saving" @change="marker.error = ''" />
                </FormItem>
                <FormItem v-if="marker.group === 'project'" label="读取字段" :html-for="'project-field-' + i"
                  :validate-status="marker.error ? 'error' : undefined" :help="marker.error || undefined">
                  <Select :id="'project-field-' + i" :ref="c => markerRef(marker.key, 'field', c)" aria-label="读取字段" v-model:value="marker.source"
                    :options="projectRefs" placeholder="请选择项目字段" :disabled="saving" @change="marker.error = ''" />
                </FormItem>
                <template v-else>
                  <div class="binding-index">
                    <FormItem label="条目序号" :html-for="'bind-index-' + i"
                      :validate-status="marker.error ? 'error' : undefined" :help="marker.error || undefined">
                      <InputNumber :id="'bind-index-' + i" :ref="c => markerRef(marker.key, 'index', c)" aria-label="条目序号" v-model:value="marker.rows[marker.group].index"
                        :min="1" :max="200" :step="1" :disabled="saving" />
                    </FormItem>
                    <FormItem label="读取字段" :html-for="'item-field-' + i">
                      <Select :id="'item-field-' + i" aria-label="读取字段" v-model:value="marker.rows[marker.group].field"
                        :options="rowFields" :virtual="false" :disabled="saving" />
                    </FormItem>
                  </div>
                  <p class="office-note">当前项目有 {{ counts[marker.group] }} 条。可填 1–200，超出实际条目的位置生成时留空。</p>
                </template>
              </template>
              <FormItem v-else-if="marker.kind === 'fixed'" label="填入内容" :html-for="'bind-fixed-' + i">
                <Input :id="'bind-fixed-' + i" aria-label="填入内容" v-model:value="marker.fixed" :maxlength="2000" :disabled="saving" />
              </FormItem>
              <p v-else-if="marker.kind === 'blank'" class="office-note">移除标记，保留下划线和边框。</p>
              <p v-else-if="marker.kind === 'signature'" class="office-note">每次生成时单独选择 PNG，不会复用旧图片。</p>
              <p v-else class="office-note">选择方式后设置实际读取内容。</p>
            </div>
          </div>
          <div class="binding-actions">
            <Pagination v-if="draft.length > bindingsPerPage" v-model:current="bindingPage"
              :page-size="bindingsPerPage" :total="draft.length" :show-size-changer="false"
              :show-less-items="true" :disabled="saving" size="small" aria-label="模板标记分页" />
            <Button v-if="selected.markers.every(marker => bindingFor(selected, marker.key))" type="default"
              :disabled="saving || generating || libraryLoading || !!libraryError" @click="generateFromSelected">用此模板直出</Button>
            <Button type="primary" html-type="submit" :loading="saving">保存绑定</Button>
          </div>
        </Form>
      </section>
    </template>

    <template v-else>
      <section class="office-section" aria-labelledby="generate-title">
        <header class="office-toolbar"><h2 id="generate-title">从项目直出</h2></header>
        <p class="office-note">以后修改项目信息、模板或绑定，不会改变已归档的成品。</p>
        <p v-if="libraryLoading" role="status" class="office-note">正在读取模板…</p>
        <div v-else-if="!templates.length && !libraryError" class="office-no-template">
          <Empty description="请先在模板与绑定页上传模板。" />
          <Button @click="emit('change-tab', 'templates')">前往模板与绑定</Button>
        </div>
        <Form v-else-if="templates.length" layout="vertical" class="office-generate" @submit="generate">
          <FormItem label="选择模板" html-for="generate-template-select">
            <Select id="generate-template-select" aria-label="选择模板" :value="generationTemplateId" :options="templateOptions" placeholder="请选择要生成的模板"
              :disabled="generating || !!libraryError" :virtual="false" @change="chooseGenerationTemplate" />
          </FormItem>
          <p v-if="!generationTemplate" class="office-note">请选择一份模板，确认后生成当前项目的文件。</p>
          <Alert v-else-if="missing.length" type="warning" show-icon message="模板绑定未完成" :description="'尚未配置：' + missing.join('、')">
            <template #action><Button @click="emit('change-tab', 'templates')">前往设置绑定</Button></template>
          </Alert>
          <template v-else>
            <Alert v-if="signatureKeys.length" class="office-alert" type="info" show-icon message="图片只盖入本次文件"
              description="签名图片不单独入库，不是数字证书签名或代签。未选文件的位置留空。" />
            <div :key="inputVersion" class="signature-fields">
              <FormItem v-for="(key, i) in signatureKeys" :key="key" :label="'位置：' + key" :html-for="'signature-file-' + i"
                extra="只接受 PNG，最多 2 MiB。">
                <input :id="'signature-file-' + i" :name="'png-' + i" type="file" accept=".png,image/png"
                  :disabled="generating" @change="files[key] = $event.target.files[0]" />
              </FormItem>
            </div>
            <FormItem v-if="signatureKeys.length">
              <Checkbox v-model:checked="signatureConsent" name="signature_confirmed" :disabled="generating">
                我有权使用本次选中的签名图片，并确认仅盖入当前所选位置。
              </Checkbox>
            </FormItem>
            <Alert v-if="generationError" class="office-alert" type="error" show-icon role="alert" :message="generationError" />
            <Button type="primary" html-type="submit" :loading="generating">生成并归档</Button>
          </template>
        </Form>
        <section v-if="currentDirectOutput" class="office-result" data-testid="direct-output" aria-labelledby="direct-output-title">
          <h3 id="direct-output-title">本次生成的文件</h3>
          <p class="office-wrap">{{ currentDirectOutput.name }}</p>
          <p class="office-note">项目：{{ currentDirectOutput.projectName }} · 模板：{{ currentDirectOutput.templateLabel }}</p>
          <Button ref="directDownload" type="primary" :href="'/api/outputs/' + pathPart(currentDirectOutput.id) + '/download'">下载本次生成文件</Button>
        </section>
      </section>

      <section class="office-section" aria-labelledby="archive-title" :aria-busy="loadingArchive">
        <header class="office-toolbar"><h2 id="archive-title">生成记录</h2></header>
        <Form class="office-filters" layout="vertical" @submit="loadArchive(1)">
          <FormItem label="搜索成品" html-for="output-search">
            <Input id="output-search" name="output-search" placeholder="文件名或模板名" :maxlength="120" allow-clear
              v-model:value="archiveQuery" @change="queueArchive" />
          </FormItem>
          <FormItem label="成品格式" html-for="output-kind">
            <Select id="output-kind" aria-label="成品格式" name="output-kind" v-model:value="archiveKind" :options="kindOptions"
              :virtual="false" @change="loadArchive(1)" />
          </FormItem>
        </Form>
        <Alert v-if="archiveError" class="office-alert" type="error" show-icon role="alert" message="未能读取生成记录" :description="archiveError">
          <template #action><Button size="small" @click="loadArchive()">重试</Button></template>
        </Alert>
        <Table v-else class="office-archive" size="small" row-key="id" :columns="titles" :data-source="archiveRows"
          :pagination="false" :loading="loadingArchive">
          <template #emptyText><Empty :description="archiveQuery.trim() || archiveKind ? '没有符合条件的成品。' : '暂无成品文件。'" /></template>
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'name'">
              <div class="office-wrap"><strong>{{ record.name }}</strong></div>
              <details v-if="record.sha256" class="output-digest">
                <summary>校验摘要</summary><code>{{ record.sha256 }}</code>
              </details>
            </template>
            <template v-else-if="column.key === 'source'">
              <div class="office-wrap">{{ record.template_name }}</div>
              <p v-if="record.template_revision" class="office-note">模板版本 {{ record.template_revision }}</p>
            </template>
            <template v-else-if="column.key === 'time'">{{ formatDate(record.created_at) }}</template>
            <template v-else-if="column.key === 'actions'">
              <div class="archive-actions">
                <Button type="link" :id="'download-' + record.id" size="small" :href="'/api/outputs/' + pathPart(record.id) + '/download'">下载成品</Button>
                <Button type="link" size="small" :href="'/api/outputs/' + pathPart(record.id) + '/receipt'">生成凭据</Button>
              </div>
            </template>
          </template>
        </Table>
        <div class="office-pagination">
          <span role="status">{{ loadingArchive ? '正在读取…' : archiveError ? '读取失败' : '第 ' + archivePage + ' / ' + Math.max(1, Math.ceil(archiveTotal / querySize)) + ' 页 · 共 ' + archiveTotal + ' 条' }}</span>
          <Button size="small" :disabled="loadingArchive || !!archiveError || archivePage <= 1" @click="loadArchive(archivePage - 1)">上一页</Button>
          <Button size="small" :disabled="loadingArchive || !!archiveError || archivePage * querySize >= archiveTotal" @click="loadArchive(archivePage + 1)">下一页</Button>
        </div>
      </section>
    </template>

    <Modal transition-name="" mask-transition-name="" v-model:open="uploadOpen" title="上传 Word 或 Excel 模板" :mask-closable="false" :keyboard="!uploading"
      :closable="!uploading" :footer="null" :width="560" :destroy-on-close="true" @cancel="cancelUpload" :after-close="restoreUploadFocus">
      <Form layout="vertical" @submit="submitUpload">
        <FormItem label="模板文件（必填）" html-for="template-file" :extra="'支持 .docx 或 .xlsx，可多选；每次最多 ' + uploadLimit + ' 份，每份最多 12 MiB。'">
          <input id="template-file" ref="fileInput" name="file" type="file" accept=".docx,.xlsx" multiple :disabled="uploading || uploadRan"
            @change="pickUploadFiles" />
        </FormItem>
        <p class="office-note">在 Word 的文字位置或 Excel 的文字单元格写 <code v-text="'{{项目名称}}'" />，上传后绑定项目字段。</p>
        <Alert v-if="uploadError" class="office-alert" type="error" show-icon role="alert" :message="uploadError" />
        <div v-if="uploadQueue.length" class="office-upload-list" aria-label="本次选中的模板">
          <p v-if="uploadRan && !uploading" role="status">{{ uploadSummary }}</p>
          <ul>
            <li v-for="item in uploadQueue" :key="item.key" data-testid="template-upload-result" :data-status="item.status">
              <div class="office-upload-row"><span class="office-wrap">{{ item.name }}</span><span>{{ uploadStatus[item.status] }}</span></div>
              <p v-if="item.detail" class="office-note">{{ item.detail }}</p>
            </li>
          </ul>
        </div>
        <div class="office-modal-actions">
          <Button :disabled="uploading" @click="cancelUpload">{{ uploadRan ? '完成' : '取消' }}</Button>
          <Button v-if="!uploading && uploadQueue.length === 1 && uploadQueue[0].status === 'failed'"
            @click="replaceFailedSingle">重新选择</Button>
          <Button v-if="!uploadRan || uploading || retryItems.length" type="primary" html-type="submit" :loading="uploading">
            {{ uploadRan && !uploading ? '重试失败项' : '上传并识别' }}
          </Button>
        </div>
      </Form>
    </Modal>
  </div>
</template>

<style scoped>
.office-view, .office-section { min-width: 0; }
.office-section { padding-block: 16px 22px; border-top: 1px solid var(--line, #d5dcd9); }
.office-section:first-of-type { padding-top: 0; border-top: 0; }
.office-toolbar, .office-links, .archive-actions, .office-pagination, .office-modal-actions, .binding-actions {
  display: flex; gap: 6px 12px; align-items: center; flex-wrap: wrap;
}
.office-toolbar { gap: 8px; justify-content: space-between; margin-bottom: 8px; }
.office-note { color: var(--muted, #4b5652); font-size: .875rem; margin: 3px 0 8px; overflow-wrap: anywhere; }
.office-links { margin-bottom: 14px; }
.office-links :deep(.ant-btn-link), .archive-actions :deep(.ant-btn-link) { padding-inline: 0; }
.office-alert { margin-block: 9px; overflow-wrap: anywhere; }
.binding { display: grid; grid-template-columns: minmax(100px, 1fr) minmax(135px, 1fr) minmax(170px, 1.55fr); gap: 12px; align-items: start; padding-block: 12px; border-bottom: 1px solid var(--line, #d5dcd9); }
.binding-value, .marker-place { min-width: 0; }
.marker-place, .output-digest, .office-wrap { overflow-wrap: anywhere; }
.binding details, .output-digest { margin-top: 6px; }
.binding details ul { margin: 4px 0; padding-inline-start: 1.35em; }
.binding-index, .office-filters { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); gap: 10px; }
.binding-index :deep(.ant-input-number), .office-view :deep(.ant-select) { width: 100%; min-width: 0; }
.office-view :deep(.ant-select-selection-search-input), .office-view :deep(.ant-select-selection-search) { min-width: 0; max-width: 100%; }
.office-view :deep(.ant-select-selection-search-input) { width: 100%; }
.binding :deep(.ant-form-item), .office-filters :deep(.ant-form-item) { margin-bottom: 6px; min-width: 0; }
.binding-actions { margin-top: 12px; justify-content: space-between; }
.office-generate { padding-top: 10px; }
.office-no-template { display: grid; justify-items: center; }
.office-pagination { margin-top: 10px; }
.office-pagination [role='status'] { margin-inline-end: auto; }
.office-modal-actions { margin-top: 15px; justify-content: end; }
.office-upload-list { margin-top: 12px; }
.office-upload-list ul { list-style: none; margin-block: 6px; padding: 0; max-height: min(39vh, 320px); overflow: auto; }
.office-upload-list li { padding: 6px 0; border-bottom: 1px solid var(--line, #d5dcd9); }
.office-upload-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; }
.office-result { margin-top: 16px; padding: 12px 14px; border: 1px solid var(--line, #d5dcd9); border-left: 3px solid var(--accent, #116653); }
.office-result h3 { margin-block: 0 4px; }
.office-result p { margin-block: 0 8px; }
input[type='file'] { display: block; max-width: 100%; width: 100%; }
:deep(.ant-table-cell) { overflow-wrap: anywhere; vertical-align: top; }
@media (max-width: 760px) {
  .binding { grid-template-columns: minmax(0, 1fr); gap: 6px; }
}
@media (max-width: 565px) {
  .office-filters { grid-template-columns: minmax(0, 1fr); gap: 4px; }
  .archive-actions { flex-direction: column; align-items: flex-start; gap: 2px; }
  .office-archive :deep(.ant-table-cell) { padding-inline: 4px; }
}
</style>
