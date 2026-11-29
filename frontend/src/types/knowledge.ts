export type KnowledgeFileType = 'pdf' | 'docx' | 'txt'

export type KnowledgeProcessingStatus =
  | 'uploaded'
  | 'processing'
  | 'completed'
  | 'failed'

export interface KnowledgeDocument {
  id: string
  filename: string
  original_filename: string
  file_type: KnowledgeFileType
  file_size: number
  content_hash: string
  processing_status: KnowledgeProcessingStatus
  processing_error: string | null
  chunk_count: number
  created_at: string
  updated_at: string
}

export interface KnowledgeDocumentListResponse {
  items: KnowledgeDocument[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface KnowledgeSearchRequest {
  query: string
  top_k?: number
  min_similarity?: number
  document_ids?: string[]
}

export interface KnowledgeSearchResult {
  document_id: string
  filename: string
  chunk_id: string
  chunk_index: number
  content: string
  page_number: number | null
  similarity: number
}

export interface KnowledgeSearchResponse {
  query: string
  results: KnowledgeSearchResult[]
  top_k: number
  min_similarity: number
}

export const KNOWLEDGE_STATUS_LABELS: Record<
  KnowledgeProcessingStatus,
  string
> = {
  uploaded: 'Uploaded',
  processing: 'Processing',
  completed: 'Completed',
  failed: 'Failed',
}
