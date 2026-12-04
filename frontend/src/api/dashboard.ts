import { requestJson } from './client'

export interface DashboardActivityItem {
  id: string
  source: 'request' | 'approval' | 'execution'
  title: string
  status: string
  request_id: string
  timestamp: string
}

export interface DashboardSummaryResponse {
  workspace_id: string
  requests_total: number | null
  requests_active: number | null
  requests_by_status: Record<string, number> | null
  requests_by_priority: Record<string, number> | null
  pending_approvals_count: number | null
  executions_by_status: Record<string, number> | null
  knowledge_documents_total: number | null
  knowledge_documents_completed: number | null
  recent_activity: DashboardActivityItem[]
}

export async function getDashboardSummary(): Promise<DashboardSummaryResponse> {
  return requestJson<DashboardSummaryResponse>('/api/dashboard/summary')
}
