import type { RequestCategory, RequestPriority } from './request'

export type WorkflowRunStatus = 'completed' | 'failed'

export type WorkflowEvidenceStatus =
  | 'sufficient'
  | 'insufficient'
  | 'conflicting'

export type WorkflowRecommendationStatus =
  | 'recommended'
  | 'needs_more_info'
  | 'escalate_review'

export interface WorkflowEvidenceSource {
  chunk_id: string
  document_id: string
  document_title: string
  original_filename: string
  chunk_index: number
  page_number: number | null
  similarity: number
  excerpt: string
}

export interface WorkflowRunRequestInput {
  top_k?: number
  min_similarity?: number
}

export interface WorkflowRunResponse {
  id: string
  request_id: string
  workflow_status: WorkflowRunStatus
  analysis_summary: string | null
  suggested_category: RequestCategory | null
  suggested_priority: RequestPriority | null
  analysis_rationale: string | null
  evidence_status: WorkflowEvidenceStatus | null
  evidence_summary: string | null
  retrieved_sources: WorkflowEvidenceSource[]
  recommendation_status: WorkflowRecommendationStatus | null
  recommended_action: string | null
  recommendation_rationale: string | null
  cited_source_chunk_ids: string[]
  cited_sources?: Array<{ document_id: string; chunk_id: string }>
  human_review_required: boolean
  error_message: string | null
  created_at: string
  completed_at: string | null
}
