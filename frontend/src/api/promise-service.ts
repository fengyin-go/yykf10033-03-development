import { request } from './client'
import type { EntryRow } from '@/data/types'

/** 承诺跟进视图的数据结构：金额字段同时保留中文和英文键，方便页面直接展示。 */
export type PromiseVersion = {
  id: number
  root_id: number
  version: number
  promise_id: number
  承诺金额: number
  承诺还款日: string
  经办人: string
  状态: string
  当前有效: boolean
  变更类型: string
  变更原因: string
  原承诺还款日: string
  原经办人: string
  已冲抵金额: number
  未兑现余额: number
  创建时间: string
}

export type PaymentRecord = {
  id: number
  root_id: number
  promise_id: number
  回单号: string
  到账金额: number
  冲抵金额: number
  未冲抵金额: number
  到账日期: string
  经办人: string
}

export type FollowUpRecord = {
  id: number
  root_id: number
  经办人: string
  催办日期: string
  允许催办余额: number
  承诺还款日: string
  备注说明: string
}

export type PromiseRow = {
  id: number
  root_id: number
  promise_id: number
  version: number
  collection_id: number
  催收单ID: number
  关联合同: string
  承诺金额: number
  已冲抵金额: number
  未兑现余额: number
  允许催办余额: number
  可继续办理: boolean
  cannot_continue_reason: string
  承诺还款日: string
  可再次催办日期: string
  可再次催办: boolean
  当前经办人: string
  经办人: string
  是否当前经办: boolean
  状态: string
  当前有效: boolean
  变更类型: string
  变更原因: string
  原承诺还款日: string
  原经办人: string
  首次承诺金额: number
  首次承诺日期: string
  首次承诺经办人: string
  历史版本数: number
  participants: string[]
  创建时间: string
  备注说明: string
  催办次数?: number
  最近催办日期?: string
}

export type PromiseHistory = {
  ok: boolean
  message: string
  promise: PromiseRow
  versions: PromiseVersion[]
  payments: PaymentRecord[]
  follow_ups?: FollowUpRecord[]
}

export type CollectionTodo = EntryRow & {
  collection_id: number
  催收单ID: number
  承诺编号: number | null
  承诺金额: number
  已冲抵金额: number
  未兑现余额: number
  允许催办余额: number
  承诺还款日: string
  可再次催办日期: string
  可再次催办: boolean
  承诺经办人: string
  是否当前经办: boolean
  承诺状态: string
  待核对: boolean
  首次承诺金额: number
  首次承诺日期: string
  首次承诺经办人: string
  promise?: PromiseRow
}

export type PromiseActionResult = {
  ok: boolean
  message: string
  entry?: unknown
}

async function readJson<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as T & { detail?: string }
  if (!response.ok) throw new Error(payload.detail || `接口返回 ${response.status}`)
  return payload
}

export async function listPromises(params: { handler?: string; includeHistory?: boolean } = {}): Promise<PromiseRow[]> {
  const query = new URLSearchParams()
  if (params.handler) query.set('handler', params.handler)
  if (params.includeHistory) query.set('include_history', 'true')
  query.set('size', '200')
  const response = await request(`/api/promise_follow/promises?${query}`)
  const payload = await readJson<{ items: PromiseRow[]; total: number }>(response)
  return payload.items
}

export async function listCollectionTodos(handler: string): Promise<CollectionTodo[]> {
  const query = new URLSearchParams({ size: '200' })
  if (handler) query.set('handler', handler)
  const response = await request(`/api/promise_follow/todos?${query}`)
  const payload = await readJson<{ items: CollectionTodo[] }>(response)
  return payload.items
}

export async function getPromiseHistory(promiseId: number): Promise<PromiseHistory> {
  const response = await request(`/api/promise_follow/promises/${promiseId}/history`)
  return await readJson<PromiseHistory>(response)
}

export async function verifyCollection(collectionId: number): Promise<{ consistent: boolean; actual_applied: number; actual_remaining: number; stored_applied: number; stored_remaining: number }> {
  const response = await request(`/api/promise_follow/collections/${collectionId}/verify`)
  return await readJson(response)
}

export async function createPromise(values: Record<string, string | number>): Promise<PromiseActionResult> {
  const response = await request('/api/promise_follow/promises', {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await readJson(response)
}

export async function recordReceipt(promiseId: number, values: Record<string, string | number>): Promise<PromiseActionResult> {
  const response = await request(`/api/promise_follow/promises/${promiseId}/receipts`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await readJson(response)
}

export async function extendPromise(promiseId: number, values: Record<string, string | number>): Promise<PromiseActionResult> {
  const response = await request(`/api/promise_follow/promises/${promiseId}/extend`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await readJson(response)
}

export async function takeoverPromise(promiseId: number, values: Record<string, string | number>): Promise<PromiseActionResult> {
  const response = await request(`/api/promise_follow/promises/${promiseId}/takeover`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await readJson(response)
}

export async function followUpPromise(promiseId: number, values: Record<string, string | number>): Promise<PromiseActionResult> {
  const response = await request(`/api/promise_follow/promises/${promiseId}/follow-ups`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await readJson(response)
}
