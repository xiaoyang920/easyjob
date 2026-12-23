import { createApp } from 'vue'
import 'element-plus/theme-chalk/base.css'
import 'element-plus/theme-chalk/el-message-box.css'
import '../../src/styles/theme.css'
import '../../src/styles/night.css'
import RoomPreview from './RoomPreview.vue'

async function mount() {
  const preview = new URLSearchParams(location.search).has('session')
    ? (await import('./NetworkPreview.vue')).default
    : RoomPreview
  createApp(preview).mount('#app')
}
void mount()
