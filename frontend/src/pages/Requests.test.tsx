import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import * as requestsApi from '../api/requests'
import { CreateRequestPage } from './CreateRequestPage'
import { RequestDetailPage } from './RequestDetailPage'
import { RequestsPage } from './RequestsPage'
import type { OperationalRequest } from '../types/request'

vi.mock('../api/requests', () => ({
  listRequests: vi.fn(),
  createRequest: vi.fn(),
  getRequest: vi.fn(),
  updateRequest: vi.fn(),
  analyzeRequest: vi.fn(),
}))

vi.mock('../api/workflow', () => ({
  getLatestRequestWorkflow: vi.fn().mockRejectedValue(
    new ApiError(404, 'No workflow run found for this request.'),
  ),
  runRequestWorkflow: vi.fn(),
}))

vi.mock('../api/approvals', () => ({
  listRequestApprovals: vi.fn().mockResolvedValue({ items: [], total: 0 }),
  createApproval: vi.fn(),
  getApproval: vi.fn(),
  approveApproval: vi.fn(),
  rejectApproval: vi.fn(),
  cancelApproval: vi.fn(),
}))

vi.mock('../api/executions', () => ({
  listTools: vi.fn().mockResolvedValue([]),
  getTool: vi.fn(),
  listRequestExecutions: vi.fn().mockResolvedValue({ items: [], total: 0 }),
  createExecution: vi.fn(),
  getExecution: vi.fn(),
  markExecutionInterrupted: vi.fn(),
}))

const SAMPLE_REQUEST: OperationalRequest = {
  id: '11111111-2222-3333-4444-555555555555',
  title: 'Grant VPN access for new analyst',
  description: 'New operations hire requires VPN credentials before Monday.',
  category: 'access_request',
  priority: 'high',
  status: 'submitted',
  created_at: '2026-11-26T12:00:00Z',
  updated_at: '2026-11-26T12:00:00Z',
  ai_summary: null,
  ai_suggested_category: null,
  ai_suggested_priority: null,
  ai_rationale: null,
  ai_analysis_status: 'not_started',
  ai_analyzed_at: null,
}

describe('RequestsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders loading state before API resolves', () => {
    vi.mocked(requestsApi.listRequests).mockImplementation(
      () => new Promise(() => {}),
    )

    render(<RequestsPage onNavigate={vi.fn()} />)
    expect(screen.getByRole('status')).toHaveTextContent(/loading requests/i)
  })

  it('renders request items when API succeeds', async () => {
    vi.mocked(requestsApi.listRequests).mockResolvedValue({
      items: [SAMPLE_REQUEST],
      total: 1,
      page: 1,
      page_size: 10,
      total_pages: 1,
    })

    render(<RequestsPage onNavigate={vi.fn()} />)

    const table = await screen.findByRole('table')
    expect(
      within(table).getByText('Grant VPN access for new analyst'),
    ).toBeInTheDocument()
    expect(within(table).getByText('11111111')).toBeInTheDocument()
    expect(within(table).getByText('Access Request')).toBeInTheDocument()
    expect(within(table).getByText('High')).toBeInTheDocument()
    expect(within(table).getByText('Submitted')).toBeInTheDocument()
  })

  it('renders empty state when no requests exist', async () => {
    vi.mocked(requestsApi.listRequests).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })

    render(<RequestsPage onNavigate={vi.fn()} />)

    expect(await screen.findByText(/no requests found/i)).toBeInTheDocument()
  })

  it('renders error state when API fails', async () => {
    vi.mocked(requestsApi.listRequests).mockRejectedValue(
      new Error('Backend service unavailable'),
    )

    render(<RequestsPage onNavigate={vi.fn()} />)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/unable to load requests/i)
    expect(alert).toHaveTextContent(/backend service unavailable/i)
  })

  it('triggers API queries when filters and search are updated', async () => {
    vi.mocked(requestsApi.listRequests).mockResolvedValue({
      items: [SAMPLE_REQUEST],
      total: 1,
      page: 1,
      page_size: 10,
      total_pages: 1,
    })

    render(<RequestsPage onNavigate={vi.fn()} />)
    await screen.findByText('Grant VPN access for new analyst')

    fireEvent.change(screen.getByLabelText('Status'), {
      target: { value: 'under_review' },
    })
    await waitFor(() => {
      expect(requestsApi.listRequests).toHaveBeenLastCalledWith(
        expect.objectContaining({
          page: 1,
          status: 'under_review',
        }),
      )
    })

    fireEvent.change(screen.getByLabelText('Category'), {
      target: { value: 'technical_issue' },
    })
    fireEvent.change(screen.getByLabelText('Priority'), {
      target: { value: 'urgent' },
    })
    fireEvent.change(screen.getByLabelText(/search title or description/i), {
      target: { value: 'VPN' },
    })
    fireEvent.submit(screen.getByRole('button', { name: 'Search' }).closest('form')!)

    await waitFor(() => {
      expect(requestsApi.listRequests).toHaveBeenLastCalledWith(
        expect.objectContaining({
          page: 1,
          status: 'under_review',
          category: 'technical_issue',
          priority: 'urgent',
          search: 'VPN',
        }),
      )
    })
  })
})

describe('CreateRequestPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('validates required fields before submitting', async () => {
    render(<CreateRequestPage onNavigate={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: /submit request/i }))

    expect(await screen.findByText(/title is required/i)).toBeInTheDocument()
    expect(screen.getByText(/description is required/i)).toBeInTheDocument()
    expect(requestsApi.createRequest).not.toHaveBeenCalled()
  })

  it('submits valid request and redirects to detail page', async () => {
    const onNavigate = vi.fn()
    vi.mocked(requestsApi.createRequest).mockResolvedValue(SAMPLE_REQUEST)

    render(<CreateRequestPage onNavigate={onNavigate} />)

    fireEvent.change(screen.getByLabelText('Title'), {
      target: { value: 'Grant VPN access for new analyst' },
    })
    fireEvent.change(screen.getByLabelText('Description'), {
      target: {
        value: 'New operations hire requires VPN credentials before Monday.',
      },
    })
    fireEvent.change(screen.getByLabelText('Category'), {
      target: { value: 'access_request' },
    })
    fireEvent.change(screen.getByLabelText('Priority'), {
      target: { value: 'high' },
    })

    fireEvent.click(screen.getByRole('button', { name: /submit request/i }))

    await waitFor(() => {
      expect(requestsApi.createRequest).toHaveBeenCalledWith({
        title: 'Grant VPN access for new analyst',
        description:
          'New operations hire requires VPN credentials before Monday.',
        category: 'access_request',
        priority: 'high',
      })
      expect(onNavigate).toHaveBeenCalledWith(
        `/requests/${SAMPLE_REQUEST.id}`,
        'Request submitted successfully.',
      )
    })
  })
})

describe('RequestDetailPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders full request details and updates allowed fields', async () => {
    vi.mocked(requestsApi.getRequest).mockResolvedValue(SAMPLE_REQUEST)
    vi.mocked(requestsApi.updateRequest).mockResolvedValue({
      ...SAMPLE_REQUEST,
      status: 'under_review',
      updated_at: '2026-11-26T12:05:00Z',
    })

    render(
      <RequestDetailPage
        requestId={SAMPLE_REQUEST.id}
        onNavigate={vi.fn()}
      />,
    )

    expect(
      await screen.findByText(`ID: ${SAMPLE_REQUEST.id}`),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: SAMPLE_REQUEST.title }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Lifecycle Status'), {
      target: { value: 'under_review' },
    })
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))

    await waitFor(() => {
      expect(requestsApi.updateRequest).toHaveBeenCalledWith(
        SAMPLE_REQUEST.id,
        { status: 'under_review' },
      )
      expect(
        screen.getByText(/request updated successfully/i),
      ).toBeInTheDocument()
    })
  })

  it('hides update form when request is in terminal status', async () => {
    vi.mocked(requestsApi.getRequest).mockResolvedValue({
      ...SAMPLE_REQUEST,
      status: 'resolved',
    })

    render(
      <RequestDetailPage
        requestId={SAMPLE_REQUEST.id}
        onNavigate={vi.fn()}
      />,
    )

    expect(
      await screen.findByText(/cannot be modified further/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /save changes/i }),
    ).not.toBeInTheDocument()
  })

  it('renders AI analysis not-started state and runs analysis without overwriting operational fields', async () => {
    vi.mocked(requestsApi.getRequest).mockResolvedValue(SAMPLE_REQUEST)

    let resolveAnalyze!: (value: OperationalRequest) => void
    vi.mocked(requestsApi.analyzeRequest).mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveAnalyze = resolve
        }),
    )

    render(
      <RequestDetailPage
        requestId={SAMPLE_REQUEST.id}
        onNavigate={vi.fn()}
      />,
    )

    const aiSection = await screen.findByRole('region', { name: /ai analysis/i })
    expect(within(aiSection).getByText('Not Started')).toBeInTheDocument()
    expect(
      within(aiSection).getByText(/has not been analyzed yet/i),
    ).toBeInTheDocument()

    const analyzeButton = within(aiSection).getByRole('button', {
      name: /analyze with ai/i,
    })
    fireEvent.click(analyzeButton)

    expect(requestsApi.analyzeRequest).toHaveBeenCalledWith(SAMPLE_REQUEST.id)
    expect(
      within(aiSection).getByRole('button', { name: /analyzing/i }),
    ).toBeDisabled()

    resolveAnalyze({
      ...SAMPLE_REQUEST,
      ai_summary: 'Employee needs VPN onboarding access before Monday.',
      ai_suggested_category: 'technical_issue',
      ai_suggested_priority: 'medium',
      ai_rationale: 'Standard onboarding access request.',
      ai_analysis_status: 'completed',
      ai_analyzed_at: '2026-11-27T13:00:00Z',
    })

    expect(
      await within(aiSection).findByText(
        'Employee needs VPN onboarding access before Monday.',
      ),
    ).toBeInTheDocument()
    expect(within(aiSection).getByText('Completed')).toBeInTheDocument()
    expect(within(aiSection).getByText('Technical Issue')).toBeInTheDocument()
    expect(within(aiSection).getByText('Medium')).toBeInTheDocument()
    expect(
      within(aiSection).getByText('Standard onboarding access request.'),
    ).toBeInTheDocument()
    expect(
      within(aiSection).getByText(/last successful analysis:/i),
    ).toBeInTheDocument()

    // Operational category and priority remain unchanged
    expect(screen.getByLabelText('Category')).toHaveValue('access_request')
    expect(screen.getByLabelText('Priority')).toHaveValue('high')
    expect(screen.getByLabelText('Lifecycle Status')).toHaveValue('submitted')
  })

  it('displays provider error and supports retry', async () => {
    vi.mocked(requestsApi.getRequest).mockResolvedValue(SAMPLE_REQUEST)
    vi.mocked(requestsApi.analyzeRequest)
      .mockRejectedValueOnce(new Error('LLM provider is temporarily unavailable.'))
      .mockResolvedValueOnce({
        ...SAMPLE_REQUEST,
        ai_summary: 'Analysis succeeded on retry.',
        ai_suggested_category: 'access_request',
        ai_suggested_priority: 'high',
        ai_rationale: 'Retry succeeded.',
        ai_analysis_status: 'completed',
        ai_analyzed_at: '2026-11-27T13:05:00Z',
      })

    render(
      <RequestDetailPage
        requestId={SAMPLE_REQUEST.id}
        onNavigate={vi.fn()}
      />,
    )

    const aiSection = await screen.findByRole('region', { name: /ai analysis/i })
    fireEvent.click(
      within(aiSection).getByRole('button', { name: /analyze with ai/i }),
    )

    const alert = await within(aiSection).findByRole('alert')
    expect(alert).toHaveTextContent(/ai analysis failed/i)
    expect(alert).toHaveTextContent(/llm provider is temporarily unavailable/i)
    expect(within(aiSection).getByText('Failed')).toBeInTheDocument()

    const retryButton = within(aiSection).getByRole('button', {
      name: /retry analysis/i,
    })
    fireEvent.click(retryButton)

    expect(
      await within(aiSection).findByText('Analysis succeeded on retry.'),
    ).toBeInTheDocument()
    expect(within(aiSection).getByText('Completed')).toBeInTheDocument()
    expect(within(aiSection).queryByRole('alert')).not.toBeInTheDocument()
  })
})
