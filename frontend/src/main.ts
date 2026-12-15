// file-viewer:generated-integration
import "../file-viewer.generated.mjs";
import { createApp, type Component } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as Icons from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import '@radix-ui/colors/sage.css'
import '@radix-ui/colors/sage-dark.css'
import '@radix-ui/colors/sage-alpha.css'
import '@radix-ui/colors/sage-dark-alpha.css'
import '@radix-ui/colors/slate.css'
import '@radix-ui/colors/slate-dark.css'
import '@radix-ui/colors/slate-alpha.css'
import '@radix-ui/colors/slate-dark-alpha.css'
import '@radix-ui/colors/black-alpha.css'
import '@radix-ui/colors/jade.css'
import '@radix-ui/colors/jade-dark.css'
import '@radix-ui/colors/jade-alpha.css'
import '@radix-ui/colors/jade-dark-alpha.css'
import '@radix-ui/colors/grass.css'
import '@radix-ui/colors/grass-dark.css'
import '@radix-ui/colors/grass-alpha.css'
import '@radix-ui/colors/grass-dark-alpha.css'
import '@radix-ui/colors/red.css'
import '@radix-ui/colors/red-dark.css'
import '@radix-ui/colors/red-alpha.css'
import '@radix-ui/colors/red-dark-alpha.css'
import '@radix-ui/colors/orange.css'
import '@radix-ui/colors/orange-dark.css'
import '@radix-ui/colors/orange-alpha.css'
import '@radix-ui/colors/orange-dark-alpha.css'
import '@radix-ui/colors/amber.css'
import '@radix-ui/colors/amber-dark.css'
import '@radix-ui/colors/amber-alpha.css'
import '@radix-ui/colors/amber-dark-alpha.css'
import '@radix-ui/colors/sky.css'
import '@radix-ui/colors/sky-dark.css'
import '@radix-ui/colors/sky-alpha.css'
import '@radix-ui/colors/sky-dark-alpha.css'
import '@radix-ui/colors/blue.css'
import '@radix-ui/colors/blue-dark.css'
import '@radix-ui/colors/blue-alpha.css'
import '@radix-ui/colors/blue-dark-alpha.css'
import '@radix-ui/colors/ruby.css'
import '@radix-ui/colors/ruby-dark.css'
import '@radix-ui/colors/ruby-alpha.css'
import '@radix-ui/colors/ruby-dark-alpha.css'
import '@radix-ui/colors/violet.css'
import '@radix-ui/colors/violet-dark.css'
import '@radix-ui/colors/violet-alpha.css'
import '@radix-ui/colors/violet-dark-alpha.css'
import '@radix-ui/colors/pink.css'
import '@radix-ui/colors/pink-dark.css'
import '@radix-ui/colors/pink-alpha.css'
import '@radix-ui/colors/pink-dark-alpha.css'
import '@radix-ui/colors/cyan.css'
import '@radix-ui/colors/cyan-dark.css'
import '@radix-ui/colors/cyan-alpha.css'
import '@radix-ui/colors/cyan-dark-alpha.css'
import '@radix-ui/colors/teal.css'
import '@radix-ui/colors/teal-dark.css'
import '@radix-ui/colors/teal-alpha.css'
import '@radix-ui/colors/teal-dark-alpha.css'
import './style.css'

import App from './App.vue'
import router from './router'
import { useThemeStore } from './stores/theme'
import { registerChartThemes } from './utils/chartTheme'
import { installImageAuthHealer } from './utils/imageAuth'

const app = createApp(App)
const pinia = createPinia()
app.use(pinia)
app.use(router)
app.use(ElementPlus, { locale: zhCn })
for (const [name, comp] of Object.entries(Icons)) {
  app.component(name, comp as Component)
}

// 主题初始化：应用持久化的明 / 暗设置，注册 ECharts 双主题
useThemeStore(pinia).init()
registerChartThemes()

// 富文本图片凭证自愈：Cookie 缺失/过期导致的裂图无需用户手动刷新即可恢复
installImageAuthHealer()

// 全局兜底：渲染 / setup 阶段的异常会留下空白或残缺界面，统一落到 500 错误页；
// 事件回调 / 侦听器等阶段仅保留控制台日志（保持原有交互与提示，避免误清屏）。
app.config.errorHandler = (err, _instance, info) => {
  console.error('[talos] 组件异常：', info, err)
  if (info === 'render function' || info === 'setup function') {
    void router.replace({ name: 'error', params: { code: '500' } }).catch(() => undefined)
  }
}

// 懒加载分包失败（多为新版本发布后浏览器仍持有旧 chunk）：先刷新一次拿到最新入口，再次失败才进 500 页
const CHUNK_RELOAD_KEY = 'tl_chunk_reload'
router.onError((error, to) => {
  const message = String((error as Error)?.message ?? error ?? '')
  if (/dynamically imported module|Importing a module script failed|Loading chunk|Failed to fetch dynamically/i.test(message)) {
    if (sessionStorage.getItem(CHUNK_RELOAD_KEY)) {
      sessionStorage.removeItem(CHUNK_RELOAD_KEY)
      void router.replace({ name: 'error', params: { code: '500' } }).catch(() => undefined)
    } else {
      sessionStorage.setItem(CHUNK_RELOAD_KEY, '1')
      window.location.reload()
    }
    return
  }
  if (to?.name !== 'error') {
    void router.replace({ name: 'error', params: { code: '500' } }).catch(() => undefined)
  }
})

app.mount('#app')
