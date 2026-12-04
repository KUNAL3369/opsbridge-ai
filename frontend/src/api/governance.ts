import { requestJson } from './client'

export interface WorkflowListItem {
  id: string
  request_id: string
  request_title: string
  workflow_status: string
  evidence_status: string | null
  recommendation_status: string | null
  created_at: string
  completed_at: string | null
}

export interface GovernanceApprovalItem {
  id: string
  request_id: string
  request_title: string
  status: string
  bound_tool_name: string | null
  bound_tool_risk: string | null
  created_by: string | null
  decided_by: string | null
  decided_at: string | null
  created_at: string
}

export interface GovernanceExecutionItem {
  id: string
  request_id: string
  request_title: string
  tool_name: string
  tool_risk: string
  status: string
  executed_by: string | null
  duration_ms: number | null
  started_at: string
  completed_at: string | null
}

export interface UnifiedAuditLogItem {
  id: string
  source: 'approval' | 'execution'
  request_id: string
  event_type: string
  from_status: string | null
  to_status: string
  actor_name: string | null
  identity_verified: boolean
  message: string | null
  created_at: string
}

export async function listWorkspaceWorkflows(limit = 25, offset = 0) {
  return requestJson<{ items: WorkflowListItem[]; total: number }>(
    `/api/workflows?limit=${limit}&offset=${offset}`,
  )
}

export async function listWorkspaceApprovals(status?: string, limit = 25, offset = 0) {
  const q = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (status) q.set('status', status)
  return requestJson<{ items: GovernanceApprovalItem[]; total: number }>(
    `/api/approvals?${q.toString()}`,
  )
}

export async function listWorkspaceExecutions(status?: string, limit = 25, offset = 0) {
  const q = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (status) q.set('status', status)
  return requestJson<{ items: GovernanceExecutionItem[]; total: number }>(
    `/api/executions?${q.toString()}`,
  )
}

export async function listWorkspaceAuditLogs(limit = 50) {
  return requestJson<{ items: UnifiedAuditLogItem[]; total: number }>(
    `/api/audit-logs?limit=${limit}`,
  )
}
