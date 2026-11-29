import { requestJson } from './client'
import type {
  KnowledgeDocument,
  KnowledgeDocumentListResponse,
  KnowledgeProcessingStatus,
  KnowledgeSearchRequest,
  KnowledgeSearchResponse,
} from '../types/knowledge'

export interface ListDocumentsParams {
  page?: number
  page_size?: number
  status?: KnowledgeProcessingStatus | ''
}

export function listKnowledgeDocuments(
  params: ListDocumentsParams = {},
): Promise<KnowledgeDocumentListResponse> {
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

  const queryString = query.toString()
  const path = queryString
    ? `/api/knowledge/documents?${queryString}`
    : '/api/knowledge/documents'
  return requestJson<KnowledgeDocumentListResponse>(path)
}

export function getKnowledgeDocument(
  documentId: string,
): Promise<KnowledgeDocument> {
  return requestJson<KnowledgeDocument>(
    `/api/knowledge/documents/${encodeURIComponent(documentId)}`,
  )
}

export function uploadKnowledgeDocument(
  file: File,
): Promise<KnowledgeDocument> {
  const formData = new FormData()
  formData.append('file', file)
  return requestJson<KnowledgeDocument>('/api/knowledge/documents', {
    method: 'POST',
    body: formData,
  })
}

export function deleteKnowledgeDocument(documentId: string): Promise<void> {
  return requestJson<void>(
    `/api/knowledge/documents/${encodeURIComponent(documentId)}`,
    {
      method: 'DELETE',
    },
  )
}

export function searchKnowledge(
  payload: KnowledgeSearchRequest,
): Promise<KnowledgeSearchResponse> {
  return requestJson<KnowledgeSearchResponse>('/api/knowledge/search', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
