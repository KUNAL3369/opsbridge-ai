import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import * as executionsApi from '../api/executions'
import { ExecutionSection } from './ExecutionSection'
import type { ApprovalSummary } from '../types/approval'
import type { ExecutionDetail, ToolMetadata } from '../types/execution'

vi.mock('../api/executions', () => ({
  listTools: vi.fn(),
  getTool: vi.fn(),
  listRequestExecutions: vi.fn(),
  createExecution: vi.fn(),
  getExecution: vi.fn(),
  markExecutionInterrupted: vi.fn(),
}))

const mockTools: ToolMetadata[] = [
  {
    name: 'check_user_access',
    description: 'Simulated read-only user access check.',
    version: '1.0.0',
    risk_classification: 'read_only',
    requires_approval: false,
    enabled: true,
    input_schema: {},
    output_schema: {},
  },
  {
    name: 'provision_test_access',
    description: 'Simulated write provisioning requiring human approval.',
    version: '1.0.0',
    risk_classification: 'simulated_write',
    requires_approval: true,
    enabled: true,
    input_schema: {},
    output_schema: {},
  },
]

const approvedApproval: ApprovalSummary = {
  id: 'aaaa1111-1111-1111-1111-111111111111',
  request_id: 'bbbb2222-2222-2222-2222-222222222222',
  workflow_run_id: 'cccc3333-3333-3333-3333-333333333333',
  status: 'approved',
  created_by: 'ops-lead',
  decided_by: 'secops-bob',
  decision_comment: 'Approved',
  decided_at: '2026-11-29T10:00:00Z',
  superseded_by_workflow_run_id: null,
  identity_verified: false,
  created_at: '2026-11-29T09:59:00Z',
  updated_at: '2026-11-29T10:00:00Z',
}

const sampleExecution: ExecutionDetail = {
  id: 'dddd4444-4444-4444-4444-444444444444',
  request_id: approvedApproval.request_id,
  approval_id: null,
  workflow_run_id: null,
  tool_name: 'check_user_access',
  tool_version: '1.0.0',
  tool_risk: 'read_only',
  status: 'succeeded',
  input_payload: {
    user_email: 'analyst@example.com',
    resource_name: 'analytics-pg',
  },
  output_payload: {
    user_email: 'analyst@example.com',
    resource_name: 'analytics-pg',
    access_status: 'not_granted',
    explanation: 'Simulated directory check',
    simulated: true,
  },
  executed_by: 'ops-1',
  idempotency_key: 'exec-key-1',
  correlation_id: 'eeee5555-5555-5555-5555-555555555555',
  error_code: null,
  error_message: null,
  started_at: '2026-11-29T10:01:00Z',
  completed_at: '2026-11-29T10:01:00Z',
  duration_ms: 2,
  is_stale_timestamp: false,
  recovery_eligible: false,
  identity_verified: false,
  created_at: '2026-11-29T10:01:00Z',
  updated_at: '2026-11-29T10:01:00Z',
  audit_history: [
    {
      id: 'ffff6666-6666-6666-6666-666666666666',
      execution_id: 'dddd4444-4444-4444-4444-444444444444',
      request_id: approvedApproval.request_id,
      approval_id: null,
      event_type: 'started',
      from_status: null,
      to_status: 'running',
      actor_name: 'ops-1',
      message: 'Execution started.',
      identity_verified: false,
      created_at: '2026-11-29T10:01:00Z',
    },
    {
      id: 'ffff7777-7777-7777-7777-777777777777',
      execution_id: 'dddd4444-4444-4444-4444-444444444444',
      request_id: approvedApproval.request_id,
      approval_id: null,
      event_type: 'succeeded',
      from_status: 'running',
      to_status: 'succeeded',
      actor_name: 'ops-1',
      message: 'Tool completed.',
      identity_verified: false,
      created_at: '2026-11-29T10:01:00Z',
    },
  ],
}

describe('ExecutionSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('retains Idempotency-Key on execution_in_progress and clears after terminal completion', async () => {
    vi.mocked(executionsApi.listTools).mockResolvedValue(mockTools)
    vi.mocked(executionsApi.listRequestExecutions)
      .mockResolvedValueOnce({ items: [], total: 0 })
      .mockResolvedValueOnce({ items: [sampleExecution], total: 1 })
    vi.mocked(executionsApi.getExecution).mockResolvedValue(sampleExecution)

    vi.mocked(executionsApi.createExecution)
      .mockRejectedValueOnce(
        new ApiError(409, 'Execution in progress', {
          detail: 'Execution in progress',
          error_code: 'execution_in_progress',
        }),
      )
      .mockResolvedValueOnce(sampleExecution)

    render(
      <ExecutionSection
        requestId={approvedApproval.request_id}
        requestStatus="submitted"
        approvals={[]}
      />,
    )

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /run read-only diagnostic tool/i }),
      ).toBeInTheDocument()
    })
    expect(screen.getByText(/simulated tools only/i)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/user email/i), {
      target: { value: 'analyst@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/resource name/i), {
      target: { value: 'analytics-pg' },
    })

    // First attempt returns execution_in_progress -> retains Idempotency-Key
    fireEvent.click(
      screen.getByRole('button', { name: /run read-only diagnostic tool/i }),
    )

    await waitFor(() => {
      expect(
        screen.getByRole('button', {
          name: /retry with same idempotency key/i,
        }),
      ).toBeInTheDocument()
    })

    const firstKey = vi.mocked(executionsApi.createExecution).mock.calls[0][1]

    // Second attempt reuses the exact same Idempotency-Key
    fireEvent.click(
      screen.getByRole('button', {
        name: /retry with same idempotency key/i,
      }),
    )

    await waitFor(() => {
      expect(screen.getByText(/simulated output/i)).toBeInTheDocument()
    })
    const secondKey = vi.mocked(executionsApi.createExecution).mock.calls[1][1]
    expect(secondKey).toBe(firstKey)
    expect(
      screen.queryByRole('button', { name: /abandon unresolved attempt/i }),
    ).not.toBeInTheDocument()
  })

  it('prevents write execution without approval, handles idempotency_conflict & abandon warning, and supports stale recovery', async () => {
    const staleRunning: ExecutionDetail = {
      ...sampleExecution,
      id: '99999999-9999-9999-9999-999999999999',
      status: 'running',
      completed_at: null,
      duration_ms: null,
      output_payload: null,
      is_stale_timestamp: true,
      recovery_eligible: true,
      audit_history: [sampleExecution.audit_history[0]],
    }
    const interruptedResult: ExecutionDetail = {
      ...staleRunning,
      status: 'interrupted',
      completed_at: '2026-11-29T10:15:00Z',
      error_code: 'execution_interrupted',
      error_message: 'Verified worker offline.',
      is_stale_timestamp: false,
      recovery_eligible: false,
      audit_history: [
        sampleExecution.audit_history[0],
        {
          ...sampleExecution.audit_history[1],
          event_type: 'interrupted',
          to_status: 'interrupted',
          message: 'Operator confirmed process inactive: Verified worker offline.',
        },
      ],
    }

    vi.mocked(executionsApi.listTools).mockResolvedValue(mockTools)
    vi.mocked(executionsApi.listRequestExecutions).mockResolvedValue({
      items: [staleRunning],
      total: 1,
    })
    vi.mocked(executionsApi.getExecution)
      .mockResolvedValueOnce(staleRunning)
      .mockResolvedValueOnce(interruptedResult)
    vi.mocked(executionsApi.markExecutionInterrupted).mockResolvedValueOnce(
      interruptedResult,
    )
    vi.mocked(executionsApi.createExecution)
      .mockRejectedValueOnce(new ApiError(0, 'Network error'))
      .mockRejectedValueOnce(
        new ApiError(409, 'Conflict', {
          detail: 'Conflict',
          error_code: 'idempotency_conflict',
        }),
      )

    const { rerender } = render(
      <ExecutionSection
        requestId={approvedApproval.request_id}
        requestStatus="submitted"
        approvals={[]}
      />,
    )

    await waitFor(() => {
      expect(
        screen.getByText(/stale running execution detected/i),
      ).toBeInTheDocument()
    })

    // Switching to write tool without approval keeps execute button disabled
    fireEvent.change(screen.getByLabelText(/registered tool/i), {
      target: { value: 'provision_test_access' },
    })
    expect(
      screen.getByText(/approval required: no unconsumed approved decision/i),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /execute simulated write tool/i }),
    ).toBeDisabled()

    // Stale recovery flow requires confirm_process_inactive
    fireEvent.change(
      screen.getByPlaceholderText(/operator label \(unverified\)/i),
      { target: { value: 'ops-lead' } },
    )
    fireEvent.change(
      screen.getByPlaceholderText(/recovery verification comment/i),
      { target: { value: 'Verified worker offline.' } },
    )
    fireEvent.click(
      screen.getByLabelText(/verified the original execution process/i),
    )
    fireEvent.click(
      screen.getByRole('button', { name: /mark execution interrupted/i }),
    )

    await waitFor(() => {
      expect(screen.getByText(/status: interrupted/i)).toBeInTheDocument()
    })

    // With approved approval provided, test network failure -> abandon warning -> idempotency_conflict
    rerender(
      <ExecutionSection
        requestId={approvedApproval.request_id}
        requestStatus="submitted"
        approvals={[approvedApproval]}
      />,
    )
    fireEvent.change(screen.getByLabelText(/registered tool/i), {
      target: { value: 'check_user_access' },
    })
    fireEvent.change(screen.getByLabelText(/user email/i), {
      target: { value: 'u@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/resource name/i), {
      target: { value: 'db' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: /run read-only diagnostic tool/i }),
    )

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /abandon unresolved attempt/i }),
      ).toBeInTheDocument()
    })
    fireEvent.click(
      screen.getByRole('button', { name: /abandon unresolved attempt/i }),
    )
    expect(
      screen.getByText(/may remain unresolved or already committed/i),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /confirm abandon key/i }))

    // Next attempt hits idempotency_conflict -> button disabled until parameters change
    fireEvent.click(
      screen.getByRole('button', { name: /run read-only diagnostic tool/i }),
    )
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('idempotency_conflict')
    })
    expect(
      screen.getByRole('button', { name: /run read-only diagnostic tool/i }),
    ).toBeDisabled()
  })
})
