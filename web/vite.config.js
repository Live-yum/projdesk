import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const output = new URL('../promaga/ui_dist/', import.meta.url)
const { dependencies: deps } = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))

// Ant 4.2.6 and its icon package can inject style elements without passing
// ConfigProvider.csp (notably component styles, effects and modal scroll lock).
// Give only these pinned vendor style emitters the server-provided nonce before
// DOM insertion. Do not globally patch document or relax the script/element policy.
const styleEntries = new Map([
  ['/ant-design-vue/es/vc-util/Dom/dynamicCSS.js', true],
  ['/@ant-design/icons-vue/es/dynamicCSS.js', true],
  ['/@ant-design/icons-vue/es/insert-css.js', false],
])
function vendorStyleNonce() {
  const handled = new Set()
  return {
    name: 'promaga-ant-style-nonce',
    enforce: 'pre',
    transform(source, id) {
      const file = id.replaceAll('\\', '/')
      const entry = [...styleEntries.keys()].find(name => file.endsWith('/node_modules'+name))
      if (!entry) return
      const emitter = /((?:const|var|let) (\w+) = document\.createElement\('style'\);)/g
      const replacements = [...source.matchAll(emitter)]
      if (replacements.length !== 1) throw Error(`Ant style emitter changed: ${entry}`)
      handled.add(entry)
      return source.replace(emitter, (match, statement, element) =>
        statement + `\n  ${element}.nonce = document.querySelector('meta[name="promaga-style-nonce"]')?.content || '';`)
    },
    generateBundle() {
      for (const [entry,required] of styleEntries) {
        if (required && !handled.has(entry)) throw Error(`Ant style emitter was not found: ${entry}`)
      }
    },
  }
}

export default defineConfig({
  base: '/ui/',
  plugins: [
    vue(),
    vendorStyleNonce(),
    {
      name: 'promaga-local-static-gzip',
      closeBundle() {
        const dir = new URL('assets/', output)
        for (const name of readdirSync(dir).filter(x => /\.(?:js|css)$/.test(x))) {
          const bytes = readFileSync(new URL(name, dir))
          writeFileSync(new URL(name + '.gz', dir), gzipSync(bytes, { level: 9 }))
        }
      },
    },
    {
      name: 'promaga-build-metadata',
      transformIndexHtml() {
        return [{ tag: 'meta', attrs: {
          name: 'promaga-ui', content: `vue@${deps.vue};ant-design-vue@${deps['ant-design-vue']}`,
        }, injectTo: 'head' }]
      },
    },
  ],
  build: {
    outDir: fileURLToPath(output),
    emptyOutDir: true,
    sourcemap: false,
  },
})
