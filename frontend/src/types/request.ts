export type RequestCategory =
  | 'access_request'
  | 'technical_issue'
  | 'billing_issue'
  | 'information_request'
  | 'general_operations'

export type RequestPriority = 'low' | 'medium' | 'high' | 'urgent'

export type RequestStatus =
  | 'submitted'
  | 'under_review'
  | 'awaiting_information'
  | 'resolved'
  | 'rejected'
  | 'cancelled'

export type AIAnalysisStatus = 'not_started' | 'completed' | 'failed'

export interface OperationalRequest {
  id: string
  workspace_id?: string
  created_by_user_id?: string | null
  title: string
  description: string
  category: RequestCategory
  priority: RequestPriority
  status: RequestStatus
  created_at: string
  updated_at: string
  ai_summary: string | null
  ai_suggested_category: RequestCategory | null
  ai_suggested_priority: RequestPriority | null
  ai_rationale: string | null
  ai_analysis_status: AIAnalysisStatus
  ai_analyzed_at: string | null
}

export interface RequestCreateInput {
  title: string
  description: string
  category: RequestCategory
  priority: RequestPriority
}

export interface RequestUpdateInput {
  title?: string
  description?: string
  category?: RequestCategory
  priority?: RequestPriority
  status?: RequestStatus
}

export interface RequestListResponse {
  items: OperationalRequest[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface RequestListParams {
  page?: number
  page_size?: number
  status?: RequestStatus | ''
  category?: RequestCategory | ''
  priority?: RequestPriority | ''
  search?: string
}

export const CATEGORY_LABELS: Record<RequestCategory, string> = {
  access_request: 'Access Request',
  technical_issue: 'Technical Issue',
  billing_issue: 'Billing Issue',
  information_request: 'Information Request',
  general_operations: 'General Operations',
}

export const PRIORITY_LABELS: Record<RequestPriority, string> = {
  low: 'Low',
  medium: 'Medium',
  high: 'High',
  urgent: 'Urgent',
}

export const STATUS_LABELS: Record<RequestStatus, string> = {
  submitted: 'Submitted',
  under_review: 'Under Review',
  awaiting_information: 'Awaiting Information',
  resolved: 'Resolved',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
}

export const AI_ANALYSIS_STATUS_LABELS: Record<AIAnalysisStatus, string> = {
  not_started: 'Not Started',
  completed: 'Completed',
  failed: 'Failed',
}

export const TERMINAL_STATUSES: ReadonlySet<RequestStatus> = new Set([
  'resolved',
  'rejected',
  'cancelled',
])

export const ALLOWED_STATUS_TRANSITIONS: Record<
  RequestStatus,
  readonly RequestStatus[]
> = {
  submitted: [
    'under_review',
    'awaiting_information',
    'resolved',
    'rejected',
    'cancelled',
  ],
  under_review: [
    'awaiting_information',
    'resolved',
    'rejected',
    'cancelled',
  ],
  awaiting_information: [
    'under_review',
    'resolved',
    'rejected',
    'cancelled',
  ],
  resolved: [],
  rejected: [],
  cancelled: [],
}

export const REQUEST_CATEGORIES = Object.keys(
  CATEGORY_LABELS,
) as RequestCategory[]

export const REQUEST_PRIORITIES = Object.keys(
  PRIORITY_LABELS,
) as RequestPriority[]

export const REQUEST_STATUSES = Object.keys(STATUS_LABELS) as RequestStatus[]
