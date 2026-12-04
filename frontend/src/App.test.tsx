import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import * as authApi from './api/auth'
import * as knowledgeApi from './api/knowledge'
import * as requestsApi from './api/requests'
import type { AuthSessionResponse } from './types/auth'

vi.mock('./api/dashboard', () => ({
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

vi.mock('./api/auth', () => ({
  login: vi.fn(),
  logout: vi.fn(),
  getMe: vi.fn(),
  switchWorkspace: vi.fn(),
  createWorkspace: vi.fn(),
  changePassword: vi.fn(),
  acceptInvitation: vi.fn(),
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
}))

vi.mock('./api/requests', () => ({
  listRequests: vi.fn(),
  createRequest: vi.fn(),
  getRequest: vi.fn(),
  updateRequest: vi.fn(),
  analyzeRequest: vi.fn(),
}))

vi.mock('./api/knowledge', () => ({
  listKnowledgeDocuments: vi.fn(),
  getKnowledgeDocument: vi.fn(),
  uploadKnowledgeDocument: vi.fn(),
  deleteKnowledgeDocument: vi.fn(),
  searchKnowledge: vi.fn(),
}))

const ownerSession: AuthSessionResponse = {
  user: {
    id: 'user-owner-1',
    email: 'owner@example.com',
    display_name: 'Owner One',
    is_active: true,
    last_login_at: '2026-11-30T00:00:00Z',
  },
  active_workspace_id: 'ws-1',
  active_workspace: {
    workspace_id: 'ws-1',
    workspace_slug: 'default',
    workspace_name: 'Default Workspace',
    role: 'owner',
    is_default: true,
  },
  workspaces: [
    {
      workspace_id: 'ws-1',
      workspace_slug: 'default',
      workspace_name: 'Default Workspace',
      role: 'owner',
      is_default: true,
    },
  ],
}

describe('App', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.replaceState({}, '', '/')
    vi.mocked(authApi.getMe).mockResolvedValue(ownerSession)
    vi.mocked(authApi.getCurrentWorkspace).mockResolvedValue({
      workspace_id: 'ws-1',
      workspace_slug: 'default',
      workspace_name: 'Default Workspace',
      is_active: true,
      role: 'owner',
      is_default: true,
      permissions: [
        'request:read',
        'request:create',
        'request:update',
        'request:analyze',
        'knowledge:read',
        'knowledge:upload',
        'knowledge:delete',
        'knowledge:search',
      ],
    })
  })

  it('renders the OpsBridge AI home page and navigates with browser back/forward', async () => {
    vi.mocked(requestsApi.listRequests).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })

    render(<App />)

    expect(
      await screen.findByRole('heading', { name: /overview/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/workspace-scoped operational telemetry/i),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('link', { name: 'Requests' }))
    expect(window.location.pathname).toBe('/requests')
    expect(
      await screen.findByRole('heading', { name: /operational requests/i }),
    ).toBeInTheDocument()

    window.history.replaceState({}, '', '/')
    fireEvent(window, new PopStateEvent('popstate'))
    expect(
      await screen.findByRole('heading', { name: /overview/i }),
    ).toBeInTheDocument()
  })

  it('navigates to the Knowledge Base route', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })

    render(<App />)
    await screen.findByRole('heading', { name: /overview/i })
    fireEvent.click(screen.getByRole('link', { name: 'Knowledge Base' }))
    expect(window.location.pathname).toBe('/knowledge')
    expect(
      await screen.findByRole('heading', { name: /knowledge base/i }),
    ).toBeInTheDocument()
  })

  it('renders a 404 view for unknown routes', async () => {
    window.history.replaceState({}, '', '/unknown/route')
    render(<App />)

    expect(
      await screen.findByRole('heading', { name: /route not found/i }),
    ).toBeInTheDocument()
    expect(screen.getByText('/unknown/route')).toBeInTheDocument()
  })
})
