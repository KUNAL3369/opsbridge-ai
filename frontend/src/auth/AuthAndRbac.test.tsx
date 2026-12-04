import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import * as authApi from '../api/auth'
import * as approvalsApi from '../api/approvals'
import {
  ApiError,
  requestJson,
  setApiWorkspaceId,
} from '../api/client'
import * as executionsApi from '../api/executions'
import * as requestsApi from '../api/requests'
import { ApprovalSection } from '../components/ApprovalSection'
import { ExecutionSection } from '../components/ExecutionSection'
import type { ApprovalDetail } from '../types/approval'
import type { AuthSessionResponse } from '../types/auth'
import type { ExecutionDetail, ToolMetadata } from '../types/execution'
import type { WorkflowRunResponse } from '../types/workflow'
import { AuthContext, type AuthContextValue } from './authContextDef'

vi.mock('../api/dashboard', () => ({
  getDashboardSummary: vi.fn().mockResolvedValue({
    workspace_id: 'ws-a',
    requests_total: 0,
    requests_active: 0,
    requests_by_status: {},
    requests_by_priority: {},
    pending_approvals_count: 0,
    executions_by_status: {},
    knowledge_documents_total: 0,
    knowledge_documents_completed: 0,
    recent_activity: [],
  }),
}))

vi.mock('../api/auth', () => ({
  login: vi.fn(),
  logout: vi.fn(),
  getMe: vi.fn(),
  switchWorkspace: vi.fn(),
  createWorkspace: vi.fn(),
  changePassword: vi.fn(),
  acceptInvitation: vi.fn(),
  forgotPassword: vi.fn(),
  resetPassword: vi.fn(),
  getCurrentWorkspace: vi.fn(),
  updateCurrentWorkspace: vi.fn(),
  setDefaultWorkspace: vi.fn(),
  listWorkspaceMembers: vi.fn(),
  updateWorkspaceMemberRole: vi.fn(),
  removeWorkspaceMember: vi.fn(),
  transferWorkspaceOwnership: vi.fn(),
  createWorkspaceInvitation: vi.fn(),
  listWorkspaceInvitations: vi.fn(),
  revokeWorkspaceInvitation: vi.fn(),
  reissueWorkspaceInvitation: vi.fn(),
  getNotificationPreferences: vi.fn(),
  updateNotificationPreferences: vi.fn(),
}))

vi.mock('../api/requests', () => ({
  listRequests: vi.fn(),
  createRequest: vi.fn(),
  getRequest: vi.fn(),
  updateRequest: vi.fn(),
  analyzeRequest: vi.fn(),
}))

vi.mock('../api/knowledge', () => ({
  listKnowledgeDocuments: vi.fn(),
  getKnowledgeDocument: vi.fn(),
  uploadKnowledgeDocument: vi.fn(),
  deleteKnowledgeDocument: vi.fn(),
  searchKnowledge: vi.fn(),
}))

vi.mock('../api/approvals', () => ({
  listRequestApprovals: vi.fn(),
  createApproval: vi.fn(),
  getApproval: vi.fn(),
  approveApproval: vi.fn(),
  rejectApproval: vi.fn(),
  cancelApproval: vi.fn(),
}))

vi.mock('../api/executions', () => ({
  listTools: vi.fn(),
  getTool: vi.fn(),
  listRequestExecutions: vi.fn(),
  createExecution: vi.fn(),
  getExecution: vi.fn(),
  markExecutionInterrupted: vi.fn(),
}))

function makeSession(
  role: 'owner' | 'admin' | 'member' | 'viewer',
  workspaceId = 'ws-a',
  workspaceName = 'Workspace Alpha',
): AuthSessionResponse {
  return {
    user: {
      id: 'user-1',
      email: 'user1@example.com',
      display_name: 'Operator One',
      is_active: true,
      last_login_at: '2026-11-30T00:00:00Z',
    },
    active_workspace_id: workspaceId,
    active_workspace: {
      workspace_id: workspaceId,
      workspace_slug: 'ws-a',
      workspace_name: workspaceName,
      role,
      is_default: true,
    },
    workspaces: [
      {
        workspace_id: 'ws-a',
        workspace_slug: 'ws-a',
        workspace_name: 'Workspace Alpha',
        role,
        is_default: true,
      },
      {
        workspace_id: 'ws-b',
        workspace_slug: 'ws-b',
        workspace_name: 'Workspace Beta',
        role: 'viewer',
        is_default: false,
      },
    ],
  }
}

function makeAuthCtx(
  role: 'owner' | 'admin' | 'member' | 'viewer',
  permissionsList: string[],
): AuthContextValue {
  const s = makeSession(role)
  const perms = new Set(permissionsList)
  return {
    loading: false,
    session: s,
    user: s.user,
    activeWorkspace: s.active_workspace,
    permissions: perms,
    workspaceEpoch: 0,
    sessionNotice: null,
    hasPermission: (p) => perms.has(p),
    signIn: vi.fn(),
    signOut: vi.fn(),
    refreshSession: vi.fn(),
    switchActiveWorkspace: vi.fn(),
    applySessionResponse: vi.fn(),
    clearSessionNotice: vi.fn(),
  }
}

describe('OPS-009D Authentication, Cookies/CSRF, Workspace Switch, and RBAC UI', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setApiWorkspaceId(null)
    window.history.replaceState({}, '', '/')
  })

  it('enforces LoginPage when unauthenticated and logs in to protected workspace routes', async () => {
    vi.mocked(authApi.getMe).mockRejectedValueOnce(
      new ApiError(401, 'Authentication required.'),
    )
    const session = makeSession('owner')
    vi.mocked(authApi.login).mockResolvedValueOnce(session)
    vi.mocked(authApi.getCurrentWorkspace).mockResolvedValue({
      workspace_id: 'ws-a',
      workspace_slug: 'ws-a',
      workspace_name: 'Workspace Alpha',
      is_active: true,
      role: 'owner',
      is_default: true,
      permissions: ['request:read', 'request:create'],
    })

    render(<App />)

    expect(
      await screen.findByRole('heading', { name: /sign in to your workspace/i }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/work email/i), {
      target: { value: 'user1@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: 'Strong-Pass-123!' },
    })
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }))

    expect(
      await screen.findByRole('heading', { name: /overview/i }),
    ).toBeInTheDocument()
    expect(screen.getByText(/workspace alpha overview/i)).toBeInTheDocument()
  })

  it('attaches credentials, X-Workspace-ID, and X-CSRF-Token headers in requestJson', async () => {
    document.cookie = 'opsbridge_csrf=csrf-token-value-xyz'
    setApiWorkspaceId('ws-tenant-123')
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    await requestJson('/api/requests', {
      method: 'POST',
      body: JSON.stringify({ title: 'hello' }),
    })

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    const [, init] = fetchSpy.mock.calls[0]
    expect(init?.credentials).toBe('include')
    const headers = init?.headers as Headers
    expect(headers.get('X-Workspace-ID')).toBe('ws-tenant-123')
    expect(headers.get('X-CSRF-Token')).toBe('csrf-token-value-xyz')
    fetchSpy.mockRestore()
  })

  it('redirects Viewer UI away from mutation actions and shows Workspace Beta on switch', async () => {
    const ownerSession = makeSession('owner', 'ws-a', 'Workspace Alpha')
    const betaSession = makeSession('viewer', 'ws-b', 'Workspace Beta')

    vi.mocked(authApi.getMe).mockResolvedValueOnce(ownerSession)
    vi.mocked(authApi.getCurrentWorkspace)
      .mockResolvedValueOnce({
        workspace_id: 'ws-a',
        workspace_slug: 'ws-a',
        workspace_name: 'Workspace Alpha',
        is_active: true,
        role: 'owner',
        is_default: true,
        permissions: ['request:read', 'request:create', 'knowledge:read'],
      })
      .mockResolvedValueOnce({
        workspace_id: 'ws-b',
        workspace_slug: 'ws-b',
        workspace_name: 'Workspace Beta',
        is_active: true,
        role: 'viewer',
        is_default: false,
        permissions: ['request:read', 'knowledge:read'],
      })
    vi.mocked(authApi.switchWorkspace).mockResolvedValueOnce(betaSession)

    render(<App />)
    await screen.findByRole('heading', { name: /overview/i })
    expect(
      screen.getByRole('button', { name: 'Create Request' }),
    ).toBeInTheDocument()

    // Switch to Workspace Beta (Viewer role)
    fireEvent.change(screen.getByLabelText(/active workspace/i), {
      target: { value: 'ws-b' },
    })

    await waitFor(() => {
      expect(screen.getByText(/workspace beta overview/i)).toBeInTheDocument()
    })
    expect(
      screen.queryByRole('button', { name: 'Create Request' }),
    ).not.toBeInTheDocument()
  })

  it('returns to LoginPage with session-expired banner when authenticated API returns 401', async () => {
    vi.mocked(authApi.getMe).mockResolvedValueOnce(makeSession('owner'))
    vi.mocked(authApi.getCurrentWorkspace).mockResolvedValueOnce({
      workspace_id: 'ws-a',
      workspace_slug: 'ws-a',
      workspace_name: 'Workspace Alpha',
      is_active: true,
      role: 'owner',
      is_default: true,
      permissions: ['request:read', 'request:create'],
    })
    vi.mocked(requestsApi.listRequests).mockImplementationOnce(async () => {
      // Simulate real fetch 401 path via requestJson
      const fetchSpy = vi
        .spyOn(globalThis, 'fetch')
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ detail: 'Session expired' }), {
            status: 401,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      try {
        return await requestJson('/api/requests')
      } finally {
        fetchSpy.mockRestore()
      }
    })

    render(<App />)
    await screen.findByRole('heading', { name: /overview/i })
    fireEvent.click(screen.getByRole('link', { name: 'Requests' }))

    expect(
      await screen.findByText(/your session expired\. please sign in again\./i),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: /sign in to your workspace/i }),
    ).toBeInTheDocument()
  })

  it('enforces Separation of Duties in ApprovalSection & verified identity badges, plus Member write/recovery guard in ExecutionSection', async () => {
    const workflowRun: WorkflowRunResponse = {
      id: 'run-1',
      request_id: 'req-1',
      workflow_status: 'completed',
      analysis_summary: 'Reset password',
      suggested_category: 'access_request',
      suggested_priority: 'medium',
      analysis_rationale: 'Policy',
      evidence_status: 'sufficient',
      evidence_summary: 'Supported',
      retrieved_sources: [
        {
          chunk_id: 'chunk-1',
          document_id: 'doc-1',
          document_title: 'Runbook',
          original_filename: 'runbook.pdf',
          chunk_index: 0,
          page_number: 1,
          similarity: 0.9,
          excerpt: 'Reset steps',
        },
      ],
      recommendation_status: 'recommended',
      recommended_action: 'Reset test password',
      recommendation_rationale: 'Valid',
      cited_source_chunk_ids: ['chunk-1'],
      human_review_required: true,
      error_message: null,
      created_at: '2026-11-30T00:00:00Z',
      completed_at: '2026-11-30T00:00:01Z',
    }
    const verifiedPendingApproval: ApprovalDetail = {
      id: 'app-1',
      request_id: 'req-1',
      workflow_run_id: 'run-1',
      status: 'pending',
      created_by: 'Operator One (user1@example.com)',
      decided_by: null,
      created_by_user_id: 'user-1',
      decided_by_user_id: null,
      decision_comment: null,
      decided_at: null,
      superseded_by_workflow_run_id: null,
      identity_verified: true,
      created_at: '2026-11-30T00:01:00Z',
      updated_at: '2026-11-30T00:01:00Z',
      workflow_run: workflowRun,
      audit_history: [
        {
          id: 'aud-1',
          approval_id: 'app-1',
          request_id: 'req-1',
          workflow_run_id: 'run-1',
          event_type: 'created',
          from_status: null,
          to_status: 'pending',
          actor_name: 'Operator One (user1@example.com)',
          actor_user_id: 'user-1',
          comment: 'Created',
          identity_verified: true,
          created_at: '2026-11-30T00:01:00Z',
        },
      ],
    }

    vi.mocked(approvalsApi.listRequestApprovals).mockResolvedValueOnce({
      items: [verifiedPendingApproval],
      total: 1,
    })
    vi.mocked(approvalsApi.getApproval).mockResolvedValueOnce(
      verifiedPendingApproval,
    )

    const adminCtx = makeAuthCtx('admin', [
      'approval:read',
      'approval:create',
      'approval:decide',
      'approval:cancel',
    ])

    render(
      <AuthContext.Provider value={adminCtx}>
        <ApprovalSection
          requestId="req-1"
          requestStatus="submitted"
          requestCreatedByUserId="user-1"
          latestWorkflowRun={workflowRun}
        />
      </AuthContext.Provider>,
    )

    await waitFor(() => {
      expect(screen.getByText(/verified identity/i)).toBeInTheDocument()
    })
    expect(
      screen.getByText(/separation of duties: you submitted this request/i),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /approve recommendation/i }),
    ).toBeDisabled()

    // ExecutionSection for Member role: allows read_only, blocks simulated_write and stale recovery
    const tools: ToolMetadata[] = [
      {
        name: 'check_user_access',
        description: 'Read only check',
        version: '1.0.0',
        risk_classification: 'read_only',
        requires_approval: false,
        enabled: true,
        input_schema: {},
        output_schema: {},
      },
      {
        name: 'reset_test_password',
        description: 'Write tool',
        version: '1.0.0',
        risk_classification: 'simulated_write',
        requires_approval: true,
        enabled: true,
        input_schema: {},
        output_schema: {},
      },
    ]
    const staleVerifiedExec: ExecutionDetail = {
      id: 'exec-1',
      request_id: 'req-1',
      approval_id: null,
      workflow_run_id: null,
      tool_name: 'check_user_access',
      tool_version: '1.0.0',
      tool_risk: 'read_only',
      status: 'running',
      input_payload: {},
      output_payload: null,
      executed_by: 'Operator One (user1@example.com)',
      executed_by_user_id: 'user-1',
      idempotency_key: 'k-1',
      correlation_id: 'corr-1',
      error_code: null,
      error_message: null,
      started_at: '2026-11-30T00:00:00Z',
      completed_at: null,
      duration_ms: null,
      is_stale_timestamp: true,
      recovery_eligible: true,
      identity_verified: true,
      created_at: '2026-11-30T00:00:00Z',
      updated_at: '2026-11-30T00:00:00Z',
      audit_history: [],
    }

    vi.mocked(executionsApi.listTools).mockResolvedValueOnce(tools)
    vi.mocked(executionsApi.listRequestExecutions).mockResolvedValueOnce({
      items: [staleVerifiedExec],
      total: 1,
    })
    vi.mocked(executionsApi.getExecution).mockResolvedValueOnce(
      staleVerifiedExec,
    )

    const memberCtx = makeAuthCtx('member', [
      'execution:read',
      'execution:run_read_only',
    ])

    render(
      <AuthContext.Provider value={memberCtx}>
        <ExecutionSection
          requestId="req-1"
          requestStatus="submitted"
          approvals={[]}
        />
      </AuthContext.Provider>,
    )

    await waitFor(() => {
      expect(
        screen.getByText(/admin or owner role is required to mark stale/i),
      ).toBeInTheDocument()
    })

    fireEvent.change(screen.getByLabelText(/registered tool/i), {
      target: { value: 'reset_test_password' },
    })
    expect(
      screen.getByText(/admin or owner role is required to execute simulated_write/i),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /execute simulated write tool/i }),
    ).toBeDisabled()
  })

  it('supports WorkspaceAdminPage invitation generation and AccountSecurityPage password update', async () => {
    vi.mocked(authApi.getMe).mockResolvedValue(makeSession('owner'))
    vi.mocked(authApi.getCurrentWorkspace).mockResolvedValue({
      workspace_id: 'ws-a',
      workspace_slug: 'ws-a',
      workspace_name: 'Workspace Alpha',
      is_active: true,
      role: 'owner',
      is_default: true,
      permissions: [
        'request:read',
        'workspace:member_read',
        'workspace:member_manage',
        'workspace:invite_manage',
        'workspace:settings_update',
        'workspace:transfer_owner',
      ],
    })
    vi.mocked(authApi.listWorkspaceMembers).mockResolvedValueOnce({
      items: [
        {
          user_id: 'user-1',
          email: 'user1@example.com',
          display_name: 'Operator One',
          is_active: true,
          role: 'owner',
          is_default: true,
          joined_at: '2026-11-30T00:00:00Z',
        },
      ],
      total: 1,
    })
    vi.mocked(authApi.listWorkspaceInvitations).mockResolvedValue({
      items: [
        {
          id: 'inv-failed',
          workspace_id: 'ws-a',
          email: 'retry-eng@example.com',
          role: 'member',
          invited_by_user_id: 'user-1',
          expires_at: '2026-12-03T00:00:00Z',
          accepted_at: null,
          revoked_at: null,
          status: 'pending',
          delivery_status: 'failed',
          delivery_provider: 'smtp',
          delivery_failure_category: 'smtp_auth_failed',
          created_at: '2026-11-30T00:00:00Z',
        },
      ],
      total: 1,
    })
    vi.mocked(authApi.createWorkspaceInvitation).mockResolvedValueOnce({
      id: 'inv-1',
      workspace_id: 'ws-a',
      email: 'new-eng@example.com',
      role: 'member',
      invited_by_user_id: 'user-1',
      expires_at: '2026-12-03T00:00:00Z',
      accepted_at: null,
      revoked_at: null,
      status: 'pending',
      delivery_status: 'disabled',
      delivery_provider: 'disabled',
      delivery_failure_category: null,
      created_at: '2026-11-30T00:00:00Z',
      invitation_token: 'one-time-token-secret-xyz',
      delivery_note: 'Email delivery is not configured in this deployment.',
    })
    vi.mocked(authApi.reissueWorkspaceInvitation).mockResolvedValueOnce({
      id: 'inv-2',
      workspace_id: 'ws-a',
      email: 'retry-eng@example.com',
      role: 'member',
      invited_by_user_id: 'user-1',
      expires_at: '2026-12-04T00:00:00Z',
      accepted_at: null,
      revoked_at: null,
      status: 'pending',
      delivery_status: 'accepted_by_provider',
      delivery_provider: 'resend',
      delivery_failure_category: null,
      created_at: '2026-11-30T00:05:00Z',
      invitation_token: 'reissued-token-abc-999',
      delivery_note: "Invitation email accepted by provider 'resend'.",
    })
    vi.mocked(authApi.changePassword).mockResolvedValueOnce({
      password_updated: true,
      sessions_rotated: true,
    })

    render(<App />)
    await screen.findByRole('heading', { name: /overview/i })

    fireEvent.click(screen.getByRole('link', { name: 'Workspace Settings' }))
    expect(
      await screen.findByRole('heading', { name: /workspace administration/i }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/invitee email/i), {
      target: { value: 'new-eng@example.com' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: /generate invitation/i }),
    )
    expect(
      await screen.findByText('one-time-token-secret-xyz'),
    ).toBeInTheDocument()
    expect(screen.getByText(/smtp_auth_failed/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /reissue & resend/i }))
    expect(
      await screen.findByText('reissued-token-abc-999'),
    ).toBeInTheDocument()
    expect(screen.getByText(/accepted_by_provider/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Operator One' }))
    expect(
      await screen.findByRole('heading', { name: /account & security/i }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/^current password$/i), {
      target: { value: 'OldPassword-123!' },
    })
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: 'NewStrongPass-999!' },
    })
    fireEvent.change(screen.getByLabelText(/^confirm new password$/i), {
      target: { value: 'NewStrongPass-999!' },
    })
    fireEvent.click(screen.getByRole('button', { name: /update password/i }))
    expect(
      await screen.findByText(/all prior active sessions have been revoked/i),
    ).toBeInTheDocument()
  })

  it('supports ForgotPasswordPage and ResetPasswordPage without persisting tokens to localStorage', async () => {
    vi.mocked(authApi.getMe).mockRejectedValue(
      new ApiError(401, 'Authentication required.'),
    )
    vi.mocked(authApi.forgotPassword).mockResolvedValueOnce({
      accepted: true,
      message:
        'If an active account matches that email address, password recovery instructions have been processed.',
    })
    vi.mocked(authApi.resetPassword).mockResolvedValueOnce({
      password_reset: true,
      sessions_revoked: true,
    })

    render(<App />)
    fireEvent.click(
      await screen.findByRole('button', { name: /forgot your password/i }),
    )
    expect(
      await screen.findByRole('heading', { name: /recover your password/i }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/work email/i), {
      target: { value: 'operator@example.com' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: /request password recovery/i }),
    )
    expect(
      await screen.findByText(/if an active account matches that email/i),
    ).toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: /have a recovery token/i }),
    )
    expect(
      await screen.findByRole('heading', { name: /^reset password$/i }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/recovery token/i), {
      target: { value: 'recovery-secret-token-123456' },
    })
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: 'Reset-Strong-Password-99!' },
    })
    fireEvent.change(screen.getByLabelText(/^confirm new password$/i), {
      target: { value: 'Reset-Strong-Password-99!' },
    })
    fireEvent.click(screen.getByRole('button', { name: /^reset password$/i }))
    expect(
      await screen.findByText(/your password has been reset/i),
    ).toBeInTheDocument()
    expect(window.localStorage.length).toBe(0)
  })
})
