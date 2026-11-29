<template>
  <section class="page promise-page" data-testid="promise-follow">
    <header class="page-head">
      <div>
        <h2>还款承诺跟进</h2>
        <p class="page-desc">
          催收登记的口头还款承诺在这里交给还款经办核对：谁认领了承诺、还差多少、
          什么时候可以再次催办，都按当前有效版本展示；历史承诺金额、日期和经办人按原记录可查。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" type="button" data-testid="open-create-promise" @click="openCreate">
          登记还款承诺
        </button>
        <label class="handler-picker">
          <span>当前经办</span>
          <select v-model="handler" data-testid="handler-select" @change="reload">
            <option v-for="name in handlers" :key="name" :value="name">{{ name }}</option>
          </select>
        </label>
        <button class="btn ghost" type="button" data-testid="refresh" @click="reload">刷新待办</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">我的有效承诺</span>
        <strong class="stat-value" data-testid="stat-active">{{ mine.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可催办余额合计</span>
        <strong class="stat-value" data-testid="stat-follow-balance">{{ totalAllowed }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">未兑现余额合计</span>
        <strong class="stat-value" data-testid="stat-remaining">{{ totalRemaining }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">今日可再次催办</span>
        <strong class="stat-value" data-testid="stat-due">{{ dueCount }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="error-banner" data-testid="error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-banner" data-testid="notice">{{ notice }}</p>

    <section class="promise-block">
      <h3>我经办的承诺</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>催收单</th>
            <th>关联合同</th>
            <th>承诺金额</th>
            <th>已冲抵</th>
            <th>未兑现余额</th>
            <th>承诺还款日</th>
            <th>可再次催办</th>
            <th>当班可继续</th>
            <th>允许催办余额</th>
            <th>当前经办</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="row in mine" :key="row.id">
            <tr :data-testid="`promise-${row.id}`" :data-status="row.状态" :data-handler="row.当前经办人">
              <td>#{{ row.collection_id }}</td>
              <td>{{ row.关联合同 }}</td>
              <td :data-testid="`promise-amount-${row.collection_id}`">{{ money(row.承诺金额) }}</td>
              <td :data-testid="`promise-applied-${row.collection_id}`">{{ money(row.已冲抵金额) }}</td>
              <td :data-testid="`promise-remaining-${row.collection_id}`">{{ money(row.未兑现余额) }}</td>
              <td :data-testid="`promise-date-${row.collection_id}`">{{ row.承诺还款日 }}</td>
              <td>
                <span :class="row.可再次催办 ? 'tag ok' : 'tag muted'">
                  {{ row.可再次催办 ? '已到可催办日期' : `到期前勿扰` }}
                </span>
              </td>
              <td>
                <span :class="row.可继续办理 ? 'tag ok' : 'tag muted'">
                  {{ row.可继续办理 ? '可继续办理' : row.cannot_continue_reason }}
                </span>
              </td>
              <td :data-testid="`promise-allowed-${row.collection_id}`">{{ money(row.允许催办余额) }}</td>
              <td>{{ row.当前经办人 }}</td>
              <td>{{ row.状态 }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`receipt-${row.id}`" @click="openReceipt(row)">
                  登记到账回单
                </button>
                <button class="link" type="button" :data-testid="`extend-${row.id}`" @click="openExtend(row)">
                  申请延期
                </button>
                <button class="link" type="button" :data-testid="`takeover-${row.id}`" @click="openTakeover(row)">
                  接手核对
                </button>
                <button class="link" type="button" :data-testid="`history-${row.id}`" @click="openHistory(row)">
                  查看承诺历史
                </button>
              </td>
            </tr>
            <tr>
              <td colspan="11" class="promise-meta">
                首次承诺：{{ money(row.首次承诺金额) }} /
                {{ row.首次承诺日期 }} / {{ row.首次承诺经办人 }}；
                当班可继续办理：{{ row.可继续办理 ? '是' : `否（${row.cannot_continue_reason}）` }}；
                允许催办余额 {{ money(row.允许催办余额) }}；
                版本 {{ row.version }}，共 {{ row.历史版本数 }} 个历史版本
              </td>
            </tr>
          </template>
          <tr v-if="!mine.length">
            <td colspan="11" class="empty-state">当前经办名下没有有效承诺</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="promise-block">
      <h3>催收待办核对</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>催收单</th>
            <th>关联合同</th>
            <th>逾期金额</th>
            <th>承诺金额</th>
            <th>已冲抵金额</th>
            <th>未兑现余额</th>
            <th>允许催办余额</th>
            <th>承诺经办人</th>
            <th>催收结果</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="todo in todos" :key="`todo-${todo.collection_id}`" :data-testid="`todo-${todo.collection_id}`">
            <td>#{{ todo.collection_id }}</td>
            <td>{{ todo.关联合同 }}</td>
            <td>{{ money(Number(todo.逾期金额)) }}</td>
            <td :data-testid="`todo-amount-${todo.collection_id}`">{{ money(todo.承诺金额) }}</td>
            <td :data-testid="`todo-applied-${todo.collection_id}`">{{ money(todo.已冲抵金额) }}</td>
            <td :data-testid="`todo-remaining-${todo.collection_id}`">{{ money(todo.未兑现余额) }}</td>
            <td>{{ money(todo.允许催办余额) }}</td>
            <td>{{ todo.承诺经办人 || '—' }}</td>
            <td>{{ todo.催收结果 || '—' }}</td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :disabled="!todo.promise"
                :data-testid="`todo-follow-${todo.collection_id}`"
                @click="followUp(todo)"
              >
                记录催办
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`todo-verify-${todo.collection_id}`"
                @click="verify(todo)"
              >
                核对回单
              </button>
              <button
                class="link"
                type="button"
                :disabled="!todo.promise"
                :data-testid="`todo-takeover-${todo.collection_id}`"
                @click="openTakeover(todo.promise!)"
              >
                接手
              </button>
            </td>
          </tr>
          <tr v-if="!todos.length">
            <td colspan="10" class="empty-state">没有待核对的催收待办</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="promise-block">
      <h3>已登记承诺（含历史版本）</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>承诺编号</th>
            <th>版本</th>
            <th>催收单</th>
            <th>承诺金额</th>
            <th>承诺还款日</th>
            <th>经办人</th>
            <th>变更类型</th>
            <th>当前有效</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in allPromises" :key="row.id" :data-testid="`version-${row.id}`">
            <td>#{{ row.id }}</td>
            <td>{{ row.version }}</td>
            <td>#{{ row.collection_id }}</td>
            <td>{{ money(row.承诺金额) }}</td>
            <td>{{ row.承诺还款日 }}</td>
            <td>{{ row.当前经办人 }}</td>
            <td>{{ row.变更类型 }}</td>
            <td>{{ row.当前有效 ? '是' : '否' }}</td>
            <td>{{ row.状态 }}</td>
            <td>
              <button class="link" type="button" @click="openHistory(row)">历史与回单</button>
            </td>
          </tr>
          <tr v-if="!allPromises.length">
            <td colspan="10" class="empty-state">还没有登记过承诺</td>
          </tr>
        </tbody>
      </table>
    </section>

    <div v-if="activeModal" class="modal-backdrop" data-testid="promise-modal">
      <form class="modal" @submit.prevent="submitModal">
        <h3>{{ modalTitle }}</h3>
        <p class="modal-hint" v-if="selected">{{ selected.关联合同 }} · 催收单 #{{ selected.collection_id }}</p>

        <template v-if="activeModal === 'receipt'">
          <label class="create-field">
            <span>到账金额</span>
            <input v-model="form.amount" data-testid="receipt-amount" required placeholder="例如 500" />
          </label>
          <label class="create-field">
            <span>到账日期</span>
            <input v-model="form.received_date" data-testid="receipt-date" required placeholder="YYYY-MM-DD" />
          </label>
          <label class="create-field">
            <span>回单号</span>
            <input v-model="form.receipt_no" data-testid="receipt-no" required placeholder="同一回单只冲抵一次" />
          </label>
        </template>

        <template v-else-if="activeModal === 'extend'">
          <label class="create-field">
            <span>更正后的承诺还款日</span>
            <input v-model="form.new_date" data-testid="extend-date" required placeholder="YYYY-MM-DD" />
          </label>
          <label class="create-field">
            <span>变更原因</span>
            <input v-model="form.reason" data-testid="extend-reason" placeholder="客户申请更正还款日期" />
          </label>
        </template>

        <template v-else-if="activeModal === 'takeover'">
          <label class="create-field">
            <span>接手经办</span>
            <select v-model="form.handler" data-testid="takeover-handler" required>
              <option v-for="name in handlers" :key="name" :value="name">{{ name }}</option>
            </select>
          </label>
          <label class="create-field">
            <span>核对已冲抵金额</span>
            <input v-model="form.expected_applied" data-testid="takeover-applied" required />
          </label>
          <label class="create-field">
            <span>核对未兑现余额</span>
            <input v-model="form.expected_remaining" data-testid="takeover-remaining" required />
          </label>
        </template>

        <template v-else-if="activeModal === 'follow'">
          <p class="modal-hint" data-testid="follow-allowed">
            当前允许催办余额：{{ money(selected?.允许催办余额 ?? 0) }}
          </p>
          <label class="create-field">
            <span>催办记录</span>
            <input v-model="form.remark" data-testid="follow-remark" placeholder="电话催办记录" />
          </label>
        </template>

        <template v-else-if="activeModal === 'create'">
          <label class="create-field">
            <span>催收单</span>
            <select v-model="form.collection_id" data-testid="create-collection" required>
              <option v-for="todo in todos" :key="todo.collection_id" :value="String(todo.collection_id)">
                #{{ todo.collection_id }} · {{ todo.关联合同 }}
              </option>
            </select>
          </label>
          <label class="create-field">
            <span>承诺金额</span>
            <input v-model="form.amount" data-testid="create-promise-amount" required placeholder="例如 800" />
          </label>
          <label class="create-field">
            <span>承诺还款日</span>
            <input v-model="form.promised_date" data-testid="create-promise-date" required placeholder="YYYY-MM-DD" />
          </label>
          <label class="create-field">
            <span>承诺经办人</span>
            <select v-model="form.handler" data-testid="create-promise-handler" required>
              <option v-for="name in handlers" :key="name" :value="name">{{ name }}</option>
            </select>
          </label>
        </template>

        <template v-else-if="activeModal === 'history'">
          <div v-if="history">
            <p class="modal-hint">
              第一次承诺：{{ money(history.promise.首次承诺金额) }} /
              {{ history.promise.首次承诺日期 }} / {{ history.promise.首次承诺经办人 }}
            </p>
            <table class="data-table compact">
              <thead>
                <tr><th>版本</th><th>金额</th><th>承诺还款日</th><th>经办人</th><th>变更类型</th><th>原经办</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in history.versions" :key="item.id" :data-testid="`history-version-${item.version}`">
                  <td>{{ item.version }}</td>
                  <td>{{ money(item.承诺金额) }}</td>
                  <td>{{ item.承诺还款日 }}</td>
                  <td>{{ item.经办人 }}</td>
                  <td>{{ item.变更类型 }}</td>
                  <td>{{ item.原经办人 || '—' }}</td>
                </tr>
              </tbody>
            </table>
            <h4>到账回单</h4>
            <table class="data-table compact">
              <thead>
                <tr><th>回单号</th><th>到账金额</th><th>冲抵金额</th><th>未冲抵</th><th>到账日期</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in history.payments" :key="item.id" :data-testid="`history-payment-${item.id}`">
                  <td>{{ item.回单号 }}</td>
                  <td>{{ money(item.到账金额) }}</td>
                  <td>{{ money(item.冲抵金额) }}</td>
                  <td>{{ money(item.未冲抵金额) }}</td>
                  <td>{{ item.到账日期 }}</td>
                </tr>
                <tr v-if="!history.payments.length">
                  <td colspan="5" class="empty-state">暂无到账回单</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>

        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button
            v-if="activeModal !== 'history'"
            class="btn primary"
            data-testid="promise-submit"
            type="submit"
            :disabled="submitting"
          >
            {{ submitting ? '提交中…' : '确认' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createPromise,
  extendPromise,
  followUpPromise,
  getPromiseHistory,
  listCollectionTodos,
  listPromises,
  recordReceipt,
  takeoverPromise,
  verifyCollection,
} from '@/api/promise-service'
import type { CollectionTodo, PromiseHistory, PromiseRow } from '@/api/promise-service'

const HANDLERS = ['催收专员A', '催收专员B', '催收专员C']
const handlers = ref<string[]>(HANDLERS)
const handler = ref(HANDLERS[0])
const mine = ref<PromiseRow[]>([])
const allPromises = ref<PromiseRow[]>([])
const todos = ref<CollectionTodo[]>([])
const errorMessage = ref('')
const notice = ref('')
const selected = ref<PromiseRow | null>(null)
const activeModal = ref<'' | 'create' | 'receipt' | 'extend' | 'takeover' | 'follow' | 'history'>('')
const history = ref<PromiseHistory | null>(null)
const submitting = ref(false)
const form = ref<Record<string, string>>({})

const modalTitle = computed(() => {
  switch (activeModal.value) {
    case 'create': return '登记还款承诺'
    case 'receipt': return '登记到账回单'
    case 'extend': return '申请延期 / 更正还款日期'
    case 'takeover': return '接手核对'
    case 'follow': return '记录再次催办'
    case 'history': return '承诺历史与回单'
    default: return ''
  }
})

const totalAllowed = computed(() => money(mine.value.reduce((sum, row) => sum + Number(row.允许催办余额 || 0), 0)))
const totalRemaining = computed(() => money(mine.value.reduce((sum, row) => sum + Number(row.未兑现余额 || 0), 0)))
const dueCount = computed(() => mine.value.filter((row) => row.可再次催办).length)

function money(value: number | string | undefined): string {
  const amount = Number(value ?? 0)
  return amount.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function today(): string {
  return new Date().toISOString().slice(0, 10)
}

async function reload() {
  errorMessage.value = ''
  try {
    const [promiseRows, todoRows] = await Promise.all([
      listPromises({ includeHistory: true }),
      listCollectionTodos(handler.value),
    ])
    allPromises.value = promiseRows
    // 待办里带着当前有效承诺，原经办和接手经办都能看到同一余额；
    // 但只有当前经办会拿到允许催办余额。
    mine.value = todoRows
      .map((todo) => todo.promise)
      .filter((row): row is PromiseRow => Boolean(row) && (row?.participants ?? []).includes(handler.value))
    todos.value = todoRows
    const names = new Set(HANDLERS)
    for (const row of promiseRows) {
      for (const name of row.participants) names.add(name)
    }
    handlers.value = [...names]
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '承诺跟进数据读取失败'
  }
}

function openCreate() {
  selected.value = null
  form.value = {
    collection_id: String(todos.value.find((todo) => !todo.promise)?.collection_id ?? todos.value[0]?.collection_id ?? ''),
    amount: '',
    promised_date: today(),
    handler: handler.value,
  }
  activeModal.value = 'create'
}

function openReceipt(row: PromiseRow) {
  selected.value = row
  form.value = { amount: '', received_date: today(), receipt_no: '' }
  activeModal.value = 'receipt'
}

function openExtend(row: PromiseRow) {
  selected.value = row
  form.value = { new_date: row.承诺还款日, reason: '客户申请更正还款日期' }
  activeModal.value = 'extend'
}

function openTakeover(row: PromiseRow) {
  selected.value = row
  form.value = {
    handler: handlers.value.find((name) => name !== row.当前经办人) ?? '催收专员B',
    expected_applied: String(row.已冲抵金额),
    expected_remaining: String(row.未兑现余额),
  }
  activeModal.value = 'takeover'
}

function openFollow(row: PromiseRow) {
  selected.value = row
  form.value = { remark: '' }
  activeModal.value = 'follow'
}

async function openHistory(row: PromiseRow) {
  selected.value = row
  history.value = null
  activeModal.value = 'history'
  try {
    history.value = await getPromiseHistory(row.root_id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '承诺历史读取失败'
  }
}

function closeModal() {
  activeModal.value = ''
  history.value = null
}

async function submitModal() {
  submitting.value = true
  errorMessage.value = ''
  notice.value = ''
  try {
    if (activeModal.value === 'create') {
      const result = await createPromise({
        collection_id: form.value.collection_id,
        amount: form.value.amount,
        promised_date: form.value.promised_date,
        handler: form.value.handler,
        remark: '催收联系结果登记的还款承诺',
      })
      if (!result.ok) throw new Error(result.message)
      notice.value = result.message
      closeModal()
      await reload()
      return
    }

    if (!selected.value) return
    const rootId = selected.value.root_id
    let result
    if (activeModal.value === 'receipt') {
      result = await recordReceipt(rootId, {
        amount: form.value.amount,
        received_date: form.value.received_date,
        receipt_no: form.value.receipt_no,
        handler: handler.value,
      })
    } else if (activeModal.value === 'extend') {
      result = await extendPromise(rootId, {
        new_date: form.value.new_date,
        reason: form.value.reason,
        handler: handler.value,
      })
    } else if (activeModal.value === 'takeover') {
      result = await takeoverPromise(rootId, {
        handler: form.value.handler,
        expected_applied: form.value.expected_applied,
        expected_remaining: form.value.expected_remaining,
        reason: '当班接手',
      })
    } else if (activeModal.value === 'follow') {
      result = await followUpPromise(rootId, {
        handler: handler.value,
        remark: form.value.remark,
      })
    }
    if (result && !result.ok) throw new Error(result.message)
    if (result) notice.value = result.message
    closeModal()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    submitting.value = false
  }
}

async function followUp(todo: CollectionTodo) {
  if (!todo.promise) return
  openFollow(todo.promise)
}

async function verify(todo: CollectionTodo) {
  errorMessage.value = ''
  notice.value = ''
  try {
    const result = await verifyCollection(todo.collection_id)
    notice.value = result.consistent
      ? `催收单 #${todo.collection_id} 核对一致：实际冲抵 ${money(result.actual_applied)}，剩余 ${money(result.actual_remaining)}`
      : `催收单 #${todo.collection_id} 不一致：待办记录 ${money(result.stored_applied)}/${money(result.stored_remaining)}，回单实际 ${money(result.actual_applied)}/${money(result.actual_remaining)}`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核对失败'
  }
}

onMounted(reload)
</script>
