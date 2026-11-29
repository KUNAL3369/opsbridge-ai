import type { WorkflowRunResponse } from './workflow'

export type ApprovalStatus =
  | 'pending'
  | 'approved'
  | 'rejected'
  | 'cancelled'
  | 'superseded'

export type ApprovalAuditEventType =
  | 'created'
  | 'approved'
  | 'rejected'
  | 'cancelled'
  | 'superseded'

export interface ApprovalCreateInput {
  workflow_run_id: string
  created_by?: string
}

export interface ApprovalDecisionInput {
  decided_by: string
  comment?: string
}

export interface ApprovalRejectInput {
  decided_by: string
  comment: string
}

export interface ApprovalAuditLogItem {
  id: string
  approval_id: string
  request_id: string
  workflow_run_id: string
  event_type: ApprovalAuditEventType
  from_status: ApprovalStatus | null
  to_status: ApprovalStatus
  actor_name: string | null
  comment: string | null
  identity_verified: boolean
  created_at: string
}

export interface ApprovalSummary {
  id: string
  request_id: string
  workflow_run_id: string
  status: ApprovalStatus
  created_by: string | null
  decided_by: string | null
  decision_comment: string | null
  decided_at: string | null
  superseded_by_workflow_run_id: string | null
  identity_verified: boolean
  created_at: string
  updated_at: string
}

export interface ApprovalDetail extends ApprovalSummary {
  workflow_run: WorkflowRunResponse
  audit_history: ApprovalAuditLogItem[]
}

export interface ApprovalListResponse {
  items: ApprovalSummary[]
  total: number
}
