import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import PromiseFollowView from '@/views/PromiseFollowView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/promise_follow', name: 'promise_follow', component: PromiseFollowView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
