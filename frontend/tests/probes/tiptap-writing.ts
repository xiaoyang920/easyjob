import { createApp } from 'vue'
import 'element-plus/theme-chalk/base.css'
import 'element-plus/theme-chalk/el-message.css'
import 'element-plus/theme-chalk/el-message-box.css'
import '../../src/styles/theme.css'
import '../../src/styles/night.css'
import WritingPreview from './WritingPreview.vue'
createApp(WritingPreview).mount('#app')
