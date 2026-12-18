import { createApp, version } from 'vue'
import 'ant-design-vue/dist/reset.css'
import App from './App.vue'

const root = document.getElementById('app')
root.dataset.vueVersion = version
createApp(App).mount(root)
