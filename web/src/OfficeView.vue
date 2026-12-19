<script>
import { shallowReactive } from 'vue';

// Keep only the transport disposition across Office remounts, never input or output data.
const outstandingGeneration = shallowReactive(new Map());
const confirmedRejection = new Set([400, 403, 404, 409, 413, 422, 429]);
</script>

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
  ['name', '名称'], ['spec', '规格'], ['quantity', '数量'], ['unit', '单位'], ['unit_price', '单价'], ['line_amount', '明细金额'], ['tax_rate', '明细税率（%）'], ['notes', '备注'],
]);
const derivedFields = [
  ['equipment_count', '设备条目数'], ['service_count', '服务条目数'], ['items_count', '全部条目数'],
  ['equipment_total', '设备金额合计'], ['service_total', '服务金额合计'], ['items_total', '全部金额合计'],
  ['equipment_summary', '设备明细摘要'], ['service_summary', '服务明细摘要'], ['items_summary', '全部明细摘要'],
];
const itemSource = /^(equipment|service|items)\.([1-9]\d?|1\d\d|200)\.(name|spec|quantity|unit|unit_price|line_amount|tax_rate|notes)$/;
const titles = [
  { title: '文件名', key: 'name', dataIndex: 'name' },
  { title: '来源', key: 'source', width: '20%' },
  { title: '生成时间', key: 'time', width: '20%' },
  { title: '操作', key: 'actions', width: '25%' },
];
const templateColumns = [
  { title: '模板名称', key: 'name' },
  { title: '格式', key: 'kind', width: '18%' },
  { title: '操作', key: 'actions', width: '32%' },
];
const kindOptions = opts([['', '全部格式'], ['docx', 'Word · DOCX'], ['xlsx', 'Excel · XLSX']]);

const templates = ref([]);
const templatesById = computed(() => new Map(templates.value.map(template => [template.id, template])));
const libraryLoading = ref(false);
const libraryError = ref('');
const selected = computed(() => templatesById.value.get(props.templateId) ?? templates.value[0]);
const templateLabels = computed(() => {
  const idsByName = new Map();
  for (const t of templates.value) {
    if (!idsByName.has(t.name)) idsByName.set(t.name, []);
    idsByName.get(t.name).push(t.id);
  }
  return new Map(templates.value.map(t => {
    const ids = idsByName.get(t.name);
    let n = 8;
    while (n < t.id.length && ids.some(id => id !== t.id && id.slice(-n) === t.id.slice(-n))) n++;
    return [t.id, { name: t.name, suffix: ids.length > 1 ? t.id.slice(-n) : '' }];
  }));
});
const templateOptions = computed(() => templates.value.map(t => {
  const suffix = templateLabels.value.get(t.id)?.suffix;
  return { value: t.id, label: t.name + ' · ' + kindTitle(t.kind) + (suffix ? ' · 编号 ' + suffix : '') };
}));
const templatePagination = computed(() => templates.value.length > querySize ? {
  pageSize: querySize,
  showSizeChanger: false,
  showTotal: count => '共 ' + count + ' 份模板',
} : false);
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
const uploadFile = ref(null);
const fileInput = ref(null);
const uploadToggle = ref(null);
let uploadProject;
let uploadSequence = 0;
const openUpload = () => {
  uploadProject = props.project.id;
  uploadSequence++;
  uploadError.value = '';
  uploadFile.value = null;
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
const missingFor = template => (template?.markers || []).filter(m => !bindingFor(template, m.key)).map(m => m.key);
const generationTemplates = computed(() => templates.value.map(template => ({ ...template,
  ...templateLabels.value.get(template.id), missing: missingFor(template),
})));
const signingKeys = template => Object.entries(template?.bindings || {})
  .filter(([, binding]) => binding.kind === 'signature').map(([key]) => key);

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
  if (!saving.value) setTemplate(id);
}
function replaceTemplate(template) {
  templates.value = [template, ...templates.value.filter(t => t.id !== template.id)];
}
function makeMarker(marker, bound) {
  const legacyParty = marker.key === '甲方' ? 'party_a' : marker.key === '乙方' ? 'party_b' : undefined;
  const alias = legacyParty ?? baseFields.find(([, label]) => label === marker.key)?.[0];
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

async function submitUpload() {
  if (uploading.value) return;
  const sequence = uploadSequence;
  uploading.value = true;
  uploadError.value = '';
  try {
    const file = checkedFile(uploadFile.value, 12);
    if (!/\.(?:docx|xlsx)$/i.test(file.name)) throw Error('只支持 .docx 和 .xlsx 模板。');
    const { template } = await api('/api/templates', { name: file.name, data: await encodeFile(file) });
    if (!alive || sequence !== uploadSequence) return;
    replaceTemplate(template);
    setTemplate(template.id);
    uploadOpen.value = false;
    emit('notice', { message: '模板已存入本机库。' });
  } catch (e) {
    if (alive && sequence === uploadSequence) uploadError.value = e.message;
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
  if (!t || saving.value) return;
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

const generationLimit = 20;
const selectedForGeneration = ref([]);
const generationRows = ref([]);
const generationMessage = ref('');
const activeBatch = ref(null);
let generationTurn = 0;
let resultKey = 0;
const scopeKey = (projectId, templateId) => projectId + '/' + templateId;
const statusOf = id => outstandingGeneration.get(scopeKey(props.project.id, id));
const eligible = id => {
  const template = templatesById.value.get(id);
  return template && template.markers?.length && !missingFor(template).length && !statusOf(id);
};
const batchIds = computed(() => selectedForGeneration.value.filter(eligible));
const canGenerate = computed(() => props.tab === 'outputs' && alive && !libraryLoading.value && !libraryError.value && !activeBatch.value);
const selectionConfig = computed(() => ({
  selectedRowKeys: batchIds.value,
  preserveSelectedRowKeys: true,
  getCheckboxProps: record => ({
    disabled: !canGenerate.value || !eligible(record.id),
    'aria-label': '勾选模板：' + record.name + (record.suffix ? '，编号 ' + record.suffix : ''),
  }),
  onChange: keys => {
    if (!canGenerate.value) return;
    const valid = keys.filter(eligible);
    if (valid.length > generationLimit) {
      generationMessage.value = '每批最多生成 ' + generationLimit + ' 份。请减少勾选项。';
      return;
    }
    generationMessage.value = '';
    selectedForGeneration.value = valid;
  },
}));
const resultLabels = {
  pending: '等待生成', generating: '生成中', succeeded: '已生成并归档', failed: '生成失败', uncertain: '结果未确认',
};
const unknownTarget = ref(null);
const signatureTarget = ref(null);
const signatureError = ref('');
const signatureConsent = ref(false);
const files = ref(Object.create(null));
const encodingSignature = ref(false);
const signatureKeys = computed(() => signingKeys(templatesById.value.get(signatureTarget.value?.id)));
const blankSignatures = computed(() => signatureKeys.value.filter(key => !files.value[key]));
const signatureOrigin = ref(null);
const signatureInput = ref(null);

function displayTemplate(id) {
  const template = templateLabels.value.get(id);
  return template ? template.name + (template.suffix ? ' · 编号 ' + template.suffix : '') : '';
}
function openTemplateBindings(id) {
  setTemplate(id);
  emit('change-tab', 'templates', { focus: true });
}
function updateSignatureFile(key, file) {
  files.value[key] = file;
  signatureConsent.value = false;
  signatureError.value = '';
}
function clearSignatureInputs() {
  signatureConsent.value = false;
  files.value = Object.create(null);
  signatureError.value = '';
}
function dismissSignature() {
  signatureTarget.value = null;
  clearSignatureInputs();
}
function cancelSignature() {
  if (!encodingSignature.value) dismissSignature();
}
function restoreSignatureFocus() {
  const origin = signatureOrigin.value;
  signatureOrigin.value = null;
  if (!activeBatch.value && origin?.isConnected) void nextTick(() => origin.focus());
}
function unknownReminder(id) {
  if (statusOf(id) === 'uncertain') unknownTarget.value = { projectId: props.project.id, id, label: displayTemplate(id) };
}
function clearUncertainty() {
  const template = unknownTarget.value;
  if (template?.projectId === props.project.id) {
    const key = scopeKey(template.projectId, template.id);
    if (outstandingGeneration.get(key) === 'uncertain') outstandingGeneration.delete(key);
    generationMessage.value = '已解除此模板的暂缓生成，未发送任何请求。';
  }
  unknownTarget.value = null;
}
async function openSigned(id, event, retry = null) {
  if (statusOf(id) === 'uncertain') return unknownReminder(id);
  const template = templatesById.value.get(id);
  if (!canGenerate.value || !eligible(id) || !signingKeys(template).length) return;
  clearSignatureInputs();
  signatureOrigin.value = event?.currentTarget || document.activeElement;
  signatureTarget.value = { id, projectId: props.project.id, turn: generationTurn, retry };
  await nextTick();
  signatureInput.value?.querySelector('input[type=file]')?.focus();
}
async function submitSigned() {
  const target = signatureTarget.value;
  if (!target || !canGenerate.value || encodingSignature.value || !eligible(target.id)) return;
  encodingSignature.value = true;
  signatureError.value = '';
  try {
    const entries = signatureKeys.value.flatMap(key => files.value[key] ? [[key, checkedFile(files.value[key], 2)]] : []);
    if (!entries.length) throw Error('请选择至少一张 PNG；如果不需要图片，请直接使用列表中的「生成」。');
    if (entries.some(([, file]) => !/\.png$/i.test(file.name))) throw Error('签名只接受 PNG 文件。');
    if (!signatureConsent.value) throw Error('请确认你有权使用选中的签名图片。');
    const value = Object.fromEntries(await Promise.all(entries.map(async ([key, file]) =>
      [key, { name: file.name, data: await encodeFile(file) }])));
    if (!alive || props.tab !== 'outputs' || target.turn !== generationTurn || signatureTarget.value !== target) return;
    dismissSignature();
    await runGeneration([target.id], { signatures: value, signature_confirmed: true }, target.retry);
  } catch (e) {
    if (alive && signatureTarget.value === target) signatureError.value = e.message;
  } finally {
    encodingSignature.value = false;
  }
}

watch([() => props.project.id, () => props.tab], () => {
  generationTurn++;
  activeBatch.value = null;
  selectedForGeneration.value = [];
  generationRows.value = [];
  generationMessage.value = '';
  unknownTarget.value = null;
  dismissSignature();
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

function generateOne(id) {
  if (statusOf(id) === 'uncertain') return unknownReminder(id);
  return runGeneration([id]);
}
function generateSelected() {
  return runGeneration(batchIds.value);
}
function retryGeneration(result, event) {
  if ((result.status !== 'failed' && result.status !== 'uncertain') || !canGenerate.value) return;
  if (statusOf(result.templateId) === 'uncertain') return unknownReminder(result.templateId);
  if (result.signed) return openSigned(result.templateId, event, result);
  return runGeneration([result.templateId], undefined, result);
}
async function runGeneration(ids, signing = null, retry = null) {
  if (!canGenerate.value || !ids.length || ids.length > generationLimit) return;
  const batch = [...new Set(ids)].filter(eligible).map(id => templatesById.value.get(id));
  if (!batch.length) return;
  const projectId = props.project.id;
  const turn = ++generationTurn;
  const current = () => alive && props.tab === 'outputs' && props.project.id === projectId && turn === generationTurn;
  const owner = Symbol('generation batch');
  activeBatch.value = owner;
  generationMessage.value = '';
  const results = batch.map(t => retry || {
    key: ++resultKey, templateId: t.id, label: displayTemplate(t.id), signed: Boolean(signing),
    status: 'pending', detail: '', output: null,
  });
  if (!retry) generationRows.value = results;
  const posted = new Set(batch.map(t => t.id));
  selectedForGeneration.value = selectedForGeneration.value.filter(id => !posted.has(id));
  let archiveNeedsRefresh = false;
  try {
    for (let i = 0; i < batch.length; i++) {
      if (!current()) break;
      const t = batch[i];
      const item = retry || generationRows.value[i];
      const key = scopeKey(projectId, t.id);
      if (outstandingGeneration.has(key)) {
        item.status = outstandingGeneration.get(key) === 'uncertain' ? 'uncertain' : 'failed';
        item.detail = '此模板已有尚待核对的生成请求，请查看生成记录。';
        continue;
      }
      item.status = 'generating';
      item.detail = '';
      item.output = null;
      outstandingGeneration.set(key, 'pending');
      try {
        const { output } = await api('/api/projects/' + pathPart(projectId) + '/generate', {
          template_id: t.id,
          ...(signing || { signatures: {}, signature_confirmed: false }),
        });
        if (!/^[a-f0-9]{32}$/.test(output?.id || '') || typeof output.name !== 'string' || !output.name || output.kind !== t.kind) {
          throw Error('系统未返回可核对的成品。');
        }
        outstandingGeneration.delete(key);
        archiveNeedsRefresh = true;
        if (current()) {
          item.status = 'succeeded';
          item.output = output;
        }
      } catch (e) {
        const definite = e.appError && confirmedRejection.has(e.status);
        if (definite) outstandingGeneration.delete(key);
        else {
          outstandingGeneration.set(key, 'uncertain');
          archiveNeedsRefresh = true;
        }
        if (current()) {
          item.status = definite ? 'failed' : 'uncertain';
          item.detail = definite ? e.message : '可能已归档。请先核对生成记录，系统不会自动重试。';
        }
      }
    }
  } finally {
    if (activeBatch.value === owner) activeBatch.value = null;
    if (current()) {
      if (archiveNeedsRefresh) void loadArchive(1);
      if (batch.length === 1 && results[0].status === 'succeeded') {
        emit('notice', { message: '文件已生成并归档：' + results[0].output.name });
      }
    }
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
          <Button ref="uploadToggle" :type="selected?.markers?.length ? 'default' : 'primary'" @click="openUpload">上传模板</Button>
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
          <Button @click="emit('change-tab', 'templates', { focus: true })">前往模板与绑定</Button>
        </div>
        <template v-else-if="!libraryError">
          <div class="generation-toolbar" data-testid="template-generation-toolbar">
            <span role="status">已选 {{ batchIds.length }} 份<span v-if="generationTemplates.length > generationLimit">（每批最多 {{ generationLimit }} 份）</span></span>
            <Button data-testid="batch-generate" type="primary" :disabled="!canGenerate || !batchIds.length"
              :loading="!!activeBatch" @click="generateSelected">生成</Button>
            <Button data-testid="clear-generation-selection" :disabled="!canGenerate || !batchIds.length"
              @click="selectedForGeneration = []">清空选择</Button>
          </div>
          <Alert v-if="generationMessage" class="office-alert" show-icon type="info" :message="generationMessage" />
          <Table class="output-templates" data-testid="output-template-list" aria-label="可用模板"
            size="small" row-key="id" :columns="templateColumns" :data-source="generationTemplates"
            :pagination="templatePagination" :row-selection="selectionConfig">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'name'">
                <div :id="'output-template-' + record.id">
                  <span>{{ record.name }}</span>
                  <span v-if="record.suffix" class="template-id">编号 {{ record.suffix }}</span>
                </div>
              </template>
              <template v-else-if="column.key === 'kind'">{{ kindTitle(record.kind) }}</template>
              <template v-else-if="column.key === 'actions'">
                <div v-if="record.missing.length">
                  <div class="office-note">尚有 {{ record.missing.length }} 项未绑定</div>
                  <Button size="small" :aria-describedby="'output-template-' + record.id" @click="openTemplateBindings(record.id)">设置绑定</Button>
                </div>
                <div v-else class="template-generation-actions">
                  <Button data-testid="generate-template" size="small" :aria-describedby="'output-template-' + record.id"
                    :disabled="!canGenerate || statusOf(record.id) === 'pending'" @click="generateOne(record.id)">生成</Button>
                  <Button v-if="signingKeys(record).length" data-testid="generate-template-with-signature" type="link" size="small"
                    :aria-describedby="'output-template-' + record.id" :disabled="!canGenerate || statusOf(record.id) === 'pending'"
                    @click="openSigned(record.id, $event)">带签名生成</Button>
                  <span v-if="statusOf(record.id) === 'uncertain'" class="office-note">上次结果未确认</span>
                </div>
              </template>
            </template>
          </Table>
        </template>
        <section v-if="generationRows.length" class="office-direct-result" data-testid="direct-output" aria-labelledby="direct-output-title">
          <h3 id="direct-output-title">本次生成结果</h3>
          <ul aria-live="polite" class="generation-results">
            <li v-for="result in generationRows" :key="result.key" data-testid="generation-result-row" :data-template-id="result.templateId" :data-status="result.status">
              <div class="generation-result-line">
                <strong>{{ result.label }}</strong><span>{{ resultLabels[result.status] }}</span>
                <Button v-if="result.output" type="link" :href="'/api/outputs/' + pathPart(result.output.id) + '/download'">下载本次生成文件</Button>
                <Button v-else-if="result.status === 'failed'" size="small" :disabled="!canGenerate"
                  @click="retryGeneration(result, $event)">重试</Button>
                <Button v-else-if="result.status === 'uncertain'" size="small" :disabled="!canGenerate"
                  @click="unknownReminder(result.templateId)" v-show="statusOf(result.templateId) === 'uncertain'">核对生成记录</Button>
              </div>
              <p v-if="result.output">{{ result.output.name }}</p>
              <p v-if="result.detail" class="office-note">{{ result.detail }}</p>
            </li>
          </ul>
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

    <Modal transition-name="" mask-transition-name="" :open="Boolean(signatureTarget)" title="带签名生成" :mask-closable="false"
      :keyboard="!encodingSignature" :closable="!encodingSignature" :footer="null" destroy-on-close
      @cancel="cancelSignature" :after-close="restoreSignatureFocus">
      <div v-if="signatureTarget" ref="signatureInput">
        <p class="office-note">项目：{{ project.name }} · 模板：{{ displayTemplate(signatureTarget.id) }}</p>
        <Form layout="vertical" @submit="submitSigned">
          <Alert class="office-alert" type="info" show-icon message="图片只盖入本次文件"
            description="签名图片不单独入库，不是数字证书签名或代签。更换图片后需重新确认授权。" />
          <Alert v-if="blankSignatures.length" type="warning" show-icon
            :message="'以下签名位置将留空：' + blankSignatures.join('、')" description="如不使用图片，请直接使用模板行中的「生成」。" />
          <FormItem v-for="(key, i) in signatureKeys" :key="key" :label="'位置：' + key" :html-for="'signature-file-' + i"
            extra="只接受 PNG，最多 2 MiB。">
            <input :id="'signature-file-' + i" :name="'png-' + i" type="file" accept=".png,image/png" :disabled="encodingSignature"
              @change="updateSignatureFile(key, $event.target.files[0])" />
          </FormItem>
          <FormItem>
            <Checkbox v-model:checked="signatureConsent" name="signature_confirmed" :disabled="encodingSignature">
              我有权使用本次选中的签名图片，并确认仅盖入当前所选位置。
            </Checkbox>
          </FormItem>
          <Alert v-if="signatureError" class="office-alert" type="error" show-icon role="alert" :message="signatureError" />
          <div class="office-modal-actions">
            <Button :disabled="encodingSignature" @click="cancelSignature">取消</Button>
            <Button type="primary" html-type="submit" :loading="encodingSignature">生成并归档</Button>
          </div>
        </Form>
      </div>
    </Modal>
    <Modal transition-name="" mask-transition-name="" :open="Boolean(unknownTarget)" title="核对生成记录"
      :mask-closable="false" :footer="null" @cancel="unknownTarget = null">
      <p class="office-note">模板：{{ unknownTarget?.label }}</p>
      <p>上次请求可能已生成文件。请先在下方生成记录查找；如有筛选，请清除筛选后再核对。解除限制不会自动生成文件。</p>
      <div class="office-modal-actions">
        <Button type="primary" @click="unknownTarget = null">返回查看</Button>
        <Button @click="clearUncertainty">已核对，解除限制</Button>
      </div>
    </Modal>

    <Modal transition-name="" mask-transition-name="" v-model:open="uploadOpen" title="上传 Word 或 Excel 模板" :mask-closable="false" :keyboard="!uploading"
      :closable="!uploading" :footer="null" :destroy-on-close="true" @cancel="cancelUpload" :after-close="restoreUploadFocus">
      <Form layout="vertical" @submit="submitUpload">
        <FormItem label="模板文件（必填）" html-for="template-file" extra="支持 .docx 或 .xlsx，每份最多 12 MiB。">
          <input id="template-file" ref="fileInput" name="file" type="file" accept=".docx,.xlsx" :disabled="uploading"
            @change="uploadFile = $event.target.files[0]" />
        </FormItem>
        <p class="office-note">在 Word 的文字位置或 Excel 的文字单元格写 <code v-text="'{{项目名称}}'" />，上传后绑定项目字段。</p>
        <Alert v-if="uploadError" class="office-alert" type="error" show-icon role="alert" :message="uploadError" />
        <div class="office-modal-actions">
          <Button :disabled="uploading" @click="cancelUpload">取消</Button>
          <Button type="primary" html-type="submit" :loading="uploading">上传并识别</Button>
        </div>
      </Form>
    </Modal>
  </div>
</template>

<style scoped>
.office-view, .office-section { min-width: 0; }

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
.template-id { display: block; width: fit-content; color: var(--muted, #4b5652); font-size: .85rem; font-variant-numeric: tabular-nums; }
.generation-toolbar, .template-generation-actions, .generation-result-line { display: flex; gap: 6px 12px; align-items: center; flex-wrap: wrap; }
.generation-toolbar [role="status"] { margin-inline-end: auto; }
.template-generation-actions { gap: 3px 5px; }
.template-generation-actions :deep(.ant-btn-link) { padding-inline: 0; }
.generation-results { margin-block: 0; padding-inline-start: 0; list-style: none; }
.generation-results > li { padding-block: 8px; border-top: 1px solid var(--line, #d5dcd9); }
.output-templates { margin-top: 10px; }
.output-templates :deep(.ant-table-cell) { overflow-wrap: anywhere; vertical-align: middle; }
.office-direct-result { margin-top: 16px; padding: 12px 14px; border: 1px solid var(--line, #d5dcd9); border-left: 3px solid var(--accent, #087e60); overflow-wrap: anywhere; }
.office-direct-result h3 { margin-block: 0 4px; }
.office-direct-result p { margin-block: 0 8px; }
@media (max-width: 420px) {
  .output-templates :deep(.ant-table-cell) { padding-inline: 5px; }
  .output-templates :deep(.ant-btn) { padding-inline: 5px; white-space: normal; }
  .output-templates :deep(.ant-btn-link) { padding-inline: 0; }
}
.office-no-template { display: grid; justify-items: center; }
.office-pagination { margin-top: 10px; }
.office-pagination [role='status'] { margin-inline-end: auto; }
.office-modal-actions { margin-top: 15px; justify-content: end; }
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
