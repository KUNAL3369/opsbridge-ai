import { requestJson } from './client'
import type {
  OperationalRequest,
  RequestCreateInput,
  RequestListParams,
  RequestListResponse,
  RequestUpdateInput,
} from '../types/request'

export function listRequests(
  params: RequestListParams = {},
): Promise<RequestListResponse> {
  const query = new URLSearchParams()
  if (params.page !== undefined) {
    query.set('page', String(params.page))
  }
  if (params.page_size !== undefined) {
    query.set('page_size', String(params.page_size))
  }
  if (params.status) {
    query.set('status', params.status)
  }
  if (params.category) {
    query.set('category', params.category)
  }
  if (params.priority) {
    query.set('priority', params.priority)
  }
  if (params.search && params.search.trim()) {
    query.set('search', params.search.trim())
  }

  const queryString = query.toString()
  const path = queryString ? `/api/requests?${queryString}` : '/api/requests'
  return requestJson<RequestListResponse>(path)
}

export function createRequest(
  payload: RequestCreateInput,
): Promise<OperationalRequest> {
  return requestJson<OperationalRequest>('/api/requests', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function getRequest(requestId: string): Promise<OperationalRequest> {
  return requestJson<OperationalRequest>(
    `/api/requests/${encodeURIComponent(requestId)}`,
  )
}

export function updateRequest(
  requestId: string,
  payload: RequestUpdateInput,
): Promise<OperationalRequest> {
  return requestJson<OperationalRequest>(
    `/api/requests/${encodeURIComponent(requestId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  )
}

export function analyzeRequest(
  requestId: string,
): Promise<OperationalRequest> {
  return requestJson<OperationalRequest>(
    `/api/requests/${encodeURIComponent(requestId)}/analyze`,
    {
      method: 'POST',
    },
  )
}
