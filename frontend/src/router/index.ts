import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import SamplingCredentialView from '@/views/SamplingCredentialView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 采样报送凭据工作台：静态版与旧开发代理入口共用同一路由形态。
    { path: '/sampling', name: 'sampling', component: SamplingCredentialView },
    {
      path: '/sampling/:deliveryNo',
      name: 'sampling-credential',
      component: SamplingCredentialView,
      props: true,
    },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
