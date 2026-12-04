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
  proposed_tool_name?: string
  proposed_arguments?: Record<string, unknown>
}

export interface ApprovalDecisionInput {
  comment?: string
}

export interface ApprovalRejectInput {
  comment: string
}

export interface ApprovalAuditLogItem {
  id: string
  workspace_id?: string
  approval_id: string
  request_id: string
  workflow_run_id: string
  event_type: ApprovalAuditEventType
  from_status: ApprovalStatus | null
  to_status: ApprovalStatus
  actor_name: string | null
  actor_user_id?: string | null
  comment: string | null
  identity_verified: boolean
  created_at: string
}

export interface ApprovalSummary {
  id: string
  workspace_id?: string
  request_id: string
  workflow_run_id: string
  status: ApprovalStatus
  created_by: string | null
  decided_by: string | null
  created_by_user_id?: string | null
  decided_by_user_id?: string | null
  decision_comment: string | null
  decided_at: string | null
  superseded_by_workflow_run_id: string | null
  identity_verified: boolean
  bound_tool_name?: string | null
  bound_tool_risk?: string | null
  bound_arguments?: Record<string, unknown> | null
  bound_provider_identity?: string | null
  bound_intent_fingerprint?: string | null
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
