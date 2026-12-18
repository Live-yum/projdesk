import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'

const read = name => readFileSync(new URL(name, import.meta.url))
const manifest = JSON.parse(read('./package.json'))
const lock = JSON.parse(read('./package-lock.json'))
for (const [name, version] of Object.entries({...manifest.dependencies,...manifest.devDependencies})) {
  assert.equal(lock.packages['node_modules/'+name].version, version, name)
}
for (const [name, info] of Object.entries(lock.packages)) {
  if (!name) continue
  assert(info.resolved?.startsWith('https://registry.npmjs.org/') && /^sha(?:512|1)-/.test(info.integrity),
    `Unexpected package source: ${name}`)
}
const root = new URL('../promaga/ui_dist/', import.meta.url)
const html = readFileSync(new URL('index.html', root), 'utf-8')
assert(html.includes(`vue@${manifest.dependencies.vue};ant-design-vue@${manifest.dependencies['ant-design-vue']}`))
assert(html.includes('PROMAGA_STYLE_NONCE'))
const assets = new URL('assets/', root)
const budget = { raw: 920 * 1024, gzip: 300 * 1024 }
const result = { raw: 0, gzip: 0 }
const names = readdirSync(assets).filter(name => /\.(?:js|css)$/.test(name))
assert(names.some(n => n.endsWith('.js')) && names.some(n => n.endsWith('.css')))
assert(!readdirSync(assets).some(n => n.endsWith('.map')))
for (const name of names) {
  const bytes = readFileSync(new URL(name, assets))
  const packed = readFileSync(new URL(name+'.gz', assets))
  assert.deepEqual(gunzipSync(packed), bytes, name)
  result.raw += bytes.length
  result.gzip += packed.length
}
for (const [name, limit] of Object.entries(budget)) assert(result[name] <= limit, `Bundle above ${name} budget`)
console.log(JSON.stringify({files:names.length, bytes:result, limit:budget}))
