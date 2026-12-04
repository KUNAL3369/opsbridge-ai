export type ToolRiskLevel = 'read_only' | 'simulated_write' | 'external_write'

export type ExecutionStatus =
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'interrupted'
  | 'unknown_outcome'

export type ExecutionAuditEventType =
  | 'started'
  | 'succeeded'
  | 'failed'
  | 'interrupted'
  | 'unknown_outcome'

export type ExecutionErrorCode =
  | 'execution_in_progress'
  | 'idempotency_conflict'
  | 'approval_consumed'
  | 'stale_workflow'
  | 'terminal_request'
  | 'tool_disabled'
  | 'approval_not_approved'
  | 'approval_binding_mismatch'
  | 'approval_identity_unverified'
  | 'external_integration_disabled'
  | 'recipient_not_allowlisted'
  | 'external_quota_exceeded'
  | 'recovery_conflict'
  | 'workflow_ineligible'
  | 'invalid_tool_arguments'
  | 'invalid_idempotency_key'
  | 'recovery_confirmation_required'
  | 'request_not_found'
  | 'tool_not_found'
  | 'approval_not_found'
  | 'execution_not_found'
  | 'persistence_failed'

export interface ToolMetadata {
  name: string
  description: string
  version: string
  risk_classification: ToolRiskLevel
  requires_approval: boolean
  enabled: boolean
  input_schema: Record<string, unknown>
  output_schema: Record<string, unknown>
}

export interface ExecutionCreateInput {
  tool_name: string
  approval_id?: string | null
  arguments: Record<string, unknown>
}

export interface ExecutionMarkInterruptedInput {
  comment: string
  confirm_process_inactive: boolean
}

export interface ExecutionAuditLogItem {
  id: string
  workspace_id?: string
  execution_id: string
  request_id: string
  approval_id: string | null
  event_type: ExecutionAuditEventType
  from_status: ExecutionStatus | null
  to_status: ExecutionStatus
  actor_name: string | null
  actor_user_id?: string | null
  message: string | null
  identity_verified: boolean
  created_at: string
}

export interface ExecutionSummary {
  id: string
  workspace_id?: string
  request_id: string
  approval_id: string | null
  workflow_run_id: string | null
  tool_name: string
  tool_version: string
  tool_risk: ToolRiskLevel
  status: ExecutionStatus
  input_payload: Record<string, unknown>
  output_payload: Record<string, unknown> | null
  executed_by: string | null
  executed_by_user_id?: string | null
  idempotency_key: string
  correlation_id: string
  error_code: string | null
  error_message: string | null
  started_at: string
  completed_at: string | null
  duration_ms: number | null
  is_stale_timestamp: boolean
  recovery_eligible: boolean
  identity_verified: boolean
  created_at: string
  updated_at: string
}

export interface ExecutionDetail extends ExecutionSummary {
  audit_history: ExecutionAuditLogItem[]
}

export interface ExecutionListResponse {
  items: ExecutionSummary[]
  total: number
}
