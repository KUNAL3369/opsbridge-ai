import { requestJson } from './client'
import type {
  AuthSessionResponse,
  NotificationPreferenceResponse,
  WorkspaceCurrentResponse,
  WorkspaceInvitationCreatedResponse,
  WorkspaceInvitationListResponse,
  WorkspaceInvitationResponse,
  WorkspaceMemberListResponse,
  WorkspaceMemberResponse,
  WorkspaceMembershipSummary,
  WorkspaceRole,
} from '../types/auth'

export function login(
  email: string,
  password: string,
): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  })
}

export function logout(): Promise<{ logged_out: boolean }> {
  return requestJson<{ logged_out: boolean }>('/api/auth/logout', {
    method: 'POST',
  })
}

export function getMe(): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>('/api/auth/me')
}

export function switchWorkspace(
  workspaceId: string,
): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>('/api/auth/workspace', {
    method: 'POST',
    body: JSON.stringify({ workspace_id: workspaceId }),
  })
}

export function createWorkspace(
  name: string,
  slug?: string,
): Promise<WorkspaceMembershipSummary> {
  return requestJson<WorkspaceMembershipSummary>('/api/workspaces', {
    method: 'POST',
    body: JSON.stringify({
      name,
      ...(slug?.trim() ? { slug: slug.trim() } : {}),
    }),
  })
}

export function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<{ password_updated: boolean; sessions_rotated: boolean }> {
  return requestJson<{ password_updated: boolean; sessions_rotated: boolean }>(
    '/api/auth/change-password',
    {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    },
  )
}

export function acceptInvitation(payload: {
  token: string
  display_name?: string
  password?: string
}): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>('/api/auth/accept-invitation', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function forgotPassword(
  email: string,
): Promise<{ accepted: boolean; message: string }> {
  return requestJson<{ accepted: boolean; message: string }>(
    '/api/auth/forgot-password',
    {
      method: 'POST',
      body: JSON.stringify({ email }),
    },
  )
}

export function resetPassword(
  token: string,
  newPassword: string,
): Promise<{ password_reset: boolean; sessions_revoked: boolean }> {
  return requestJson<{ password_reset: boolean; sessions_revoked: boolean }>(
    '/api/auth/reset-password',
    {
      method: 'POST',
      body: JSON.stringify({ token, new_password: newPassword }),
    },
  )
}

export function getCurrentWorkspace(): Promise<WorkspaceCurrentResponse> {
  return requestJson<WorkspaceCurrentResponse>('/api/workspaces/current')
}

export function updateCurrentWorkspace(payload: {
  name?: string
  slug?: string
}): Promise<WorkspaceCurrentResponse> {
  return requestJson<WorkspaceCurrentResponse>('/api/workspaces/current', {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export function setDefaultWorkspace(): Promise<WorkspaceCurrentResponse> {
  return requestJson<WorkspaceCurrentResponse>(
    '/api/workspaces/current/default',
    {
      method: 'POST',
    },
  )
}

export function listWorkspaceMembers(): Promise<WorkspaceMemberListResponse> {
  return requestJson<WorkspaceMemberListResponse>(
    '/api/workspaces/current/members',
  )
}

export function updateWorkspaceMemberRole(
  userId: string,
  role: WorkspaceRole,
): Promise<WorkspaceMemberResponse> {
  return requestJson<WorkspaceMemberResponse>(
    `/api/workspaces/current/members/${encodeURIComponent(userId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    },
  )
}

export function removeWorkspaceMember(userId: string): Promise<void> {
  return requestJson<void>(
    `/api/workspaces/current/members/${encodeURIComponent(userId)}`,
    {
      method: 'DELETE',
    },
  )
}

export function transferWorkspaceOwnership(
  targetUserId: string,
): Promise<WorkspaceMemberListResponse> {
  return requestJson<WorkspaceMemberListResponse>(
    '/api/workspaces/current/transfer-ownership',
    {
      method: 'POST',
      body: JSON.stringify({ target_user_id: targetUserId }),
    },
  )
}

export function createWorkspaceInvitation(payload: {
  email: string
  role: WorkspaceRole
  expires_in_hours?: number
}): Promise<WorkspaceInvitationCreatedResponse> {
  return requestJson<WorkspaceInvitationCreatedResponse>(
    '/api/workspaces/current/invitations',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export function listWorkspaceInvitations(): Promise<WorkspaceInvitationListResponse> {
  return requestJson<WorkspaceInvitationListResponse>(
    '/api/workspaces/current/invitations',
  )
}

export function revokeWorkspaceInvitation(
  invitationId: string,
): Promise<WorkspaceInvitationResponse> {
  return requestJson<WorkspaceInvitationResponse>(
    `/api/workspaces/current/invitations/${encodeURIComponent(invitationId)}`,
    {
      method: 'DELETE',
    },
  )
}

export function reissueWorkspaceInvitation(
  invitationId: string,
): Promise<WorkspaceInvitationCreatedResponse> {
  return requestJson<WorkspaceInvitationCreatedResponse>(
    `/api/workspaces/current/invitations/${encodeURIComponent(invitationId)}/reissue`,
    {
      method: 'POST',
    },
  )
}

export function getNotificationPreferences(): Promise<NotificationPreferenceResponse> {
  return requestJson<NotificationPreferenceResponse>(
    '/api/workspaces/current/notification-preferences',
  )
}

export function updateNotificationPreferences(payload: {
  email_enabled?: boolean
  approval_events_enabled?: boolean
  execution_events_enabled?: boolean
}): Promise<NotificationPreferenceResponse> {
  return requestJson<NotificationPreferenceResponse>(
    '/api/workspaces/current/notification-preferences',
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  )
}
