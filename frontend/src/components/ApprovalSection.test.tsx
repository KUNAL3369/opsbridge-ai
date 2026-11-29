import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as approvalsApi from '../api/approvals'
import { ApiError } from '../api/client'
import { ApprovalSection } from './ApprovalSection'
import type { ApprovalDetail } from '../types/approval'
import type { WorkflowRunResponse } from '../types/workflow'

vi.mock('../api/approvals', () => ({
  listRequestApprovals: vi.fn(),
  createApproval: vi.fn(),
  getApproval: vi.fn(),
  approveApproval: vi.fn(),
  rejectApproval: vi.fn(),
  cancelApproval: vi.fn(),
}))

const eligibleWorkflowRun: WorkflowRunResponse = {
  id: 'aaaa1111-1111-1111-1111-111111111111',
  request_id: 'bbbb2222-2222-2222-2222-222222222222',
  workflow_status: 'completed',
  analysis_summary: 'Provision read-only DB role.',
  suggested_category: 'access_request',
  suggested_priority: 'medium',
  analysis_rationale: 'Mentions manager approval.',
  evidence_status: 'sufficient',
  evidence_summary: 'DB policy supports replica read role.',
  retrieved_sources: [
    {
      chunk_id: 'cccc3333-3333-3333-3333-333333333333',
      document_id: 'dddd4444-4444-4444-4444-444444444444',
      document_title: 'db_policy.pdf',
      original_filename: 'db_policy.pdf',
      chunk_index: 0,
      page_number: 2,
      similarity: 0.91,
      excerpt: 'Read-only replica access requires manager approval.',
    },
  ],
  recommendation_status: 'recommended',
  recommended_action: 'Grant analytics_ro read-only role after verifying approval.',
  recommendation_rationale: 'Supported by policy.',
  cited_source_chunk_ids: ['cccc3333-3333-3333-3333-333333333333'],
  human_review_required: true,
  error_message: null,
  created_at: '2026-11-29T10:00:00Z',
  completed_at: '2026-11-29T10:00:02Z',
}

const pendingApprovalDetail: ApprovalDetail = {
  id: 'eeee5555-5555-5555-5555-555555555555',
  request_id: eligibleWorkflowRun.request_id,
  workflow_run_id: eligibleWorkflowRun.id,
  status: 'pending',
  created_by: 'ops-lead',
  decided_by: null,
  decision_comment: null,
  decided_at: null,
  superseded_by_workflow_run_id: null,
  identity_verified: false,
  created_at: '2026-11-29T10:01:00Z',
  updated_at: '2026-11-29T10:01:00Z',
  workflow_run: eligibleWorkflowRun,
  audit_history: [
    {
      id: 'ffff6666-6666-6666-6666-666666666666',
      approval_id: 'eeee5555-5555-5555-5555-555555555555',
      request_id: eligibleWorkflowRun.request_id,
      workflow_run_id: eligibleWorkflowRun.id,
      event_type: 'created',
      from_status: null,
      to_status: 'pending',
      actor_name: 'ops-lead',
      comment: 'Approval request created for eligible workflow recommendation.',
      identity_verified: false,
      created_at: '2026-11-29T10:01:00Z',
    },
  ],
}

describe('ApprovalSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('allows creating an approval from an eligible workflow run and approving it once', async () => {
    const approvedDetail: ApprovalDetail = {
      ...pendingApprovalDetail,
      status: 'approved',
      decided_by: 'secops-bob',
      decision_comment: 'Verified ticket.',
      decided_at: '2026-11-29T10:02:00Z',
      audit_history: [
        ...pendingApprovalDetail.audit_history,
        {
          id: 'ffff7777-7777-7777-7777-777777777777',
          approval_id: pendingApprovalDetail.id,
          request_id: eligibleWorkflowRun.request_id,
          workflow_run_id: eligibleWorkflowRun.id,
          event_type: 'approved',
          from_status: 'pending',
          to_status: 'approved',
          actor_name: 'secops-bob',
          comment: 'Verified ticket.',
          identity_verified: false,
          created_at: '2026-11-29T10:02:00Z',
        },
      ],
    }

    vi.mocked(approvalsApi.listRequestApprovals)
      .mockResolvedValueOnce({ items: [], total: 0 })
      .mockResolvedValueOnce({ items: [pendingApprovalDetail], total: 1 })
      .mockResolvedValueOnce({ items: [approvedDetail], total: 1 })
    vi.mocked(approvalsApi.createApproval).mockResolvedValueOnce(
      pendingApprovalDetail,
    )
    vi.mocked(approvalsApi.getApproval)
      .mockResolvedValueOnce(pendingApprovalDetail)
      .mockResolvedValueOnce(approvedDetail)
    vi.mocked(approvalsApi.approveApproval).mockResolvedValueOnce(approvedDetail)

    render(
      <ApprovalSection
        requestId={eligibleWorkflowRun.request_id}
        requestStatus="submitted"
        latestWorkflowRun={eligibleWorkflowRun}
      />,
    )

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /request human approval/i }),
      ).toBeInTheDocument()
    })
    expect(
      screen.getByText(/unverified self-reported operator labels/i),
    ).toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: /request human approval/i }),
    )

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /approve recommendation/i }),
      ).toBeInTheDocument()
    })

    // Missing reviewer label validation
    fireEvent.click(
      screen.getByRole('button', { name: /approve recommendation/i }),
    )
    expect(screen.getByRole('alert')).toHaveTextContent(
      /reviewer label is required/i,
    )

    fireEvent.change(screen.getByLabelText(/reviewer label/i), {
      target: { value: 'secops-bob' },
    })
    fireEvent.change(screen.getByLabelText(/decision comment/i), {
      target: { value: 'Verified ticket.' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: /approve recommendation/i }),
    )

    await waitFor(() => {
      expect(screen.getByText(/recorded decision \(read-only\)/i)).toBeInTheDocument()
    })
    expect(
      screen.queryByRole('button', { name: /approve recommendation/i }),
    ).not.toBeInTheDocument()
    expect(screen.getByText(/immutable audit history \(2\)/i)).toBeInTheDocument()
  })

  it('blocks approval CTA for ineligible workflow runs and enforces rejection comments + handles 409', async () => {
    const ineligibleRun: WorkflowRunResponse = {
      ...eligibleWorkflowRun,
      evidence_status: 'insufficient',
      recommendation_status: 'needs_more_info',
    }
    vi.mocked(approvalsApi.listRequestApprovals).mockResolvedValueOnce({
      items: [],
      total: 0,
    })

    const { rerender } = render(
      <ApprovalSection
        requestId={eligibleWorkflowRun.request_id}
        requestStatus="submitted"
        latestWorkflowRun={ineligibleRun}
      />,
    )

    await waitFor(() => {
      expect(
        screen.getByText(/only recommendations with status "recommended"/i),
      ).toBeInTheDocument()
    })
    expect(
      screen.queryByRole('button', { name: /request human approval/i }),
    ).not.toBeInTheDocument()

    // Simulate pending approval that hits 409 conflict on reject after validating comment
    vi.mocked(approvalsApi.listRequestApprovals).mockResolvedValue({
      items: [pendingApprovalDetail],
      total: 1,
    })
    vi.mocked(approvalsApi.getApproval).mockResolvedValue(pendingApprovalDetail)
    vi.mocked(approvalsApi.rejectApproval).mockRejectedValueOnce(
      new ApiError(409, 'Approval has been superseded.'),
    )

    rerender(
      <ApprovalSection
        requestId={eligibleWorkflowRun.request_id}
        requestStatus="submitted"
        latestWorkflowRun={{ ...eligibleWorkflowRun, id: '1234' }}
      />,
    )

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /reject recommendation/i }),
      ).toBeInTheDocument()
    })

    fireEvent.change(screen.getByLabelText(/reviewer label/i), {
      target: { value: 'secops-bob' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: /reject recommendation/i }),
    )
    expect(screen.getByRole('alert')).toHaveTextContent(
      /decision comment is required when rejecting/i,
    )

    fireEvent.change(screen.getByLabelText(/decision comment/i), {
      target: { value: 'Need schema name' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: /reject recommendation/i }),
    )
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Approval has been superseded.',
      )
    })
  })
})
