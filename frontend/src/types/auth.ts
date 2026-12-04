export type WorkspaceRole = 'owner' | 'admin' | 'member' | 'viewer'

export interface UserSummary {
  id: string
  email: string
  display_name: string
  is_active: boolean
  last_login_at: string | null
}

export interface WorkspaceMembershipSummary {
  workspace_id: string
  workspace_slug: string
  workspace_name: string
  role: WorkspaceRole
  is_default: boolean
}

export interface AuthSessionResponse {
  user: UserSummary
  active_workspace_id: string | null
  active_workspace: WorkspaceMembershipSummary | null
  workspaces: WorkspaceMembershipSummary[]
}

export interface WorkspaceCurrentResponse {
  workspace_id: string
  workspace_slug: string
  workspace_name: string
  is_active: boolean
  role: WorkspaceRole
  is_default: boolean
  permissions: string[]
}

export interface WorkspaceMemberResponse {
  user_id: string
  email: string
  display_name: string
  is_active: boolean
  role: WorkspaceRole
  is_default: boolean
  joined_at: string
}

export interface WorkspaceMemberListResponse {
  items: WorkspaceMemberResponse[]
  total: number
}

export type InvitationDeliveryStatus =
  | 'disabled'
  | 'pending'
  | 'processing'
  | 'accepted_by_provider'
  | 'failed'
  | 'unknown_outcome'

export interface WorkspaceInvitationResponse {
  id: string
  workspace_id: string
  email: string
  role: WorkspaceRole
  invited_by_user_id: string
  expires_at: string
  accepted_at: string | null
  revoked_at: string | null
  status: 'pending' | 'accepted' | 'revoked' | 'expired'
  delivery_status?: InvitationDeliveryStatus
  delivery_provider?: string
  delivery_failure_category?: string | null
  created_at: string
}

export interface NotificationPreferenceResponse {
  workspace_id: string
  user_id: string
  email_enabled: boolean
  approval_events_enabled: boolean
  execution_events_enabled: boolean
}

export interface WorkspaceInvitationCreatedResponse
  extends WorkspaceInvitationResponse {
  invitation_token: string
  delivery_note: string
}

export interface WorkspaceInvitationListResponse {
  items: WorkspaceInvitationResponse[]
  total: number
}

export const ROLE_LABELS: Record<WorkspaceRole, string> = {
  owner: 'Owner',
  admin: 'Admin',
  member: 'Member',
  viewer: 'Viewer',
}
