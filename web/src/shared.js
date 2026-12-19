export const projectDirections = { party_a:'对甲方', party_b:'对乙方' }
export const startupFields = [
  ['name','项目名称'], ['direction','项目方向'], ['party_a','甲方名称'], ['party_b','乙方名称'],
  ['contract_no','合同号'], ['order_no','订单号'], ['order_amount','订单金额'], ['tax_rate','订单税率（%）'],
]
export const extraProjectFields = [
  ['code','项目编号'], ['status','状态'], ['customer','客户 / 联系单位'],
  ['date','项目日期'], ['amount','项目金额'], ['notes','备注'],
]
export const baseFields = [...startupFields, ...extraProjectFields]
export const statusLabels = { planning:'筹备中', active:'进行中', done:'已完成', on_hold:'暂停' }
export const parties = { party_a:'甲方', party_b:'乙方', internal:'内部' }
export const itemType = { equipment:'设备', service:'服务' }
export const tabLabels = { project:'基础信息', items:'设备与服务', tasks:'待办', materials:'项目材料', templates:'模板与绑定', outputs:'直出与归档' }
export const kindTitle = kind => kind === 'docx' ? 'Word · DOCX' : 'Excel · XLSX'
export const idPath = value => encodeURIComponent(value)
export const projectPayload = project => Object.fromEntries([
  ...baseFields.map(([key]) => [key, project[key] ?? '']), ['fields', project.fields || {}], ['items', project.items || []],
])

export async function api(path, data, method = 'POST', signal) {
  let response
  try {
    response = await fetch(path, data === undefined ? { signal } : {
      signal, method, headers: { 'Content-Type':'application/json', 'X-Promaga':'1' }, body: JSON.stringify(data),
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw Error('无法访问本机服务，请重试。')
  }
  const json = await response.json().catch(() => null)
  if (!response.ok || !json) {
    const appError = typeof json?.error === 'string' && Boolean(json.error.trim())
    throw Object.assign(Error(appError ? json.error : '读取失败，请确认本机服务正在运行。'), {
      status: response.status,
      appError,
    })
  }
  return json
}

export function today(date = new Date()) {
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(x => String(x).padStart(2, '0')).join('-')
}

export function formatDate(value) {
  const date = new Date(value)
  return value && Number.isFinite(date.getTime()) ? date.toLocaleString('zh-CN') : value || '—'
}

export function checkedFile(file, limitMiB) {
  if (!(file instanceof File) || !file.size) throw Error('请选择一个非空文件。')
  if (file.size > limitMiB * 1024 * 1024) throw Error(`文件大于 ${limitMiB} MiB，请选择较小的文件。`)
  return file
}

export function encodeFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1])
    reader.onerror = () => reject(Error('无法读取所选文件。'))
    reader.readAsDataURL(file)
  })
}
