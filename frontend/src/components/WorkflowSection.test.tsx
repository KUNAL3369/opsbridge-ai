import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import * as workflowApi from '../api/workflow'
import { WorkflowSection } from './WorkflowSection'
import type { WorkflowRunResponse } from '../types/workflow'

vi.mock('../api/workflow', () => ({
  getLatestRequestWorkflow: vi.fn(),
  runRequestWorkflow: vi.fn(),
}))

const mockWorkflowRun: WorkflowRunResponse = {
  id: '11111111-1111-1111-1111-111111111111',
  request_id: '22222222-2222-2222-2222-222222222222',
  workflow_status: 'completed',
  analysis_summary: 'User requests read-only replica access.',
  suggested_category: 'access_request',
  suggested_priority: 'medium',
  analysis_rationale: 'Mentions database access and manager approval.',
  evidence_status: 'sufficient',
  evidence_summary: 'Internal DB policy defines replica sign-off requirements.',
  retrieved_sources: [
    {
      chunk_id: '33333333-3333-3333-3333-333333333333',
      document_id: '44444444-4444-4444-4444-444444444444',
      document_title: 'db_access_policy.pdf',
      original_filename: 'db_access_policy.pdf',
      chunk_index: 0,
      page_number: 3,
      similarity: 0.912,
      excerpt:
        'Read-only production replica access requires documented manager sign-off.',
    },
  ],
  recommendation_status: 'recommended',
  recommended_action: 'Verify manager approval and provision read-only role.',
  recommendation_rationale: 'Supported by Database Access Policy section 3.',
  cited_source_chunk_ids: ['33333333-3333-3333-3333-333333333333'],
  human_review_required: true,
  error_message: null,
  created_at: '2026-11-28T10:00:00Z',
  completed_at: '2026-11-28T10:00:02Z',
}

describe('WorkflowSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows empty state cleanly when latest run returns 404 and runs workflow on click', async () => {
    vi.mocked(workflowApi.getLatestRequestWorkflow).mockRejectedValueOnce(
      new ApiError(404, 'No workflow run found for this request.'),
    )
    vi.mocked(workflowApi.runRequestWorkflow).mockResolvedValueOnce(
      mockWorkflowRun,
    )

    render(
      <WorkflowSection requestId="22222222-2222-2222-2222-222222222222" />,
    )

    await waitFor(() => {
      expect(
        screen.getByText(/no operations assistant workflow run has been executed/i),
      ).toBeInTheDocument()
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: /run ai operations assistant/i }),
    )

    await waitFor(() => {
      expect(
        screen.getByText(
          'Verify manager approval and provision read-only role.',
        ),
      ).toBeInTheDocument()
    })

    expect(workflowApi.runRequestWorkflow).toHaveBeenCalledWith(
      '22222222-2222-2222-2222-222222222222',
      { top_k: 5 },
    )
    expect(screen.getByText(/human review required/i)).toBeInTheDocument()
    expect(screen.getByText('db_access_policy.pdf')).toBeInTheDocument()
    expect(screen.getByText('Page 3')).toBeInTheDocument()
    expect(screen.getByText('Cited')).toBeInTheDocument()
    expect(screen.getByText(/vector similarity: 0\.912/i)).toBeInTheDocument()
  })

  it('renders persisted workflow run loaded on mount and handles run errors', async () => {
    vi.mocked(workflowApi.getLatestRequestWorkflow).mockResolvedValue(
      mockWorkflowRun,
    )
    vi.mocked(workflowApi.runRequestWorkflow).mockRejectedValueOnce(
      new ApiError(502, 'LLM returned invalid output.'),
    )

    render(
      <WorkflowSection requestId="22222222-2222-2222-2222-222222222222" />,
    )

    await waitFor(() => {
      expect(
        screen.getByText(
          'Verify manager approval and provision read-only role.',
        ),
      ).toBeInTheDocument()
    })

    fireEvent.click(
      screen.getByRole('button', { name: /re-run ai operations assistant/i }),
    )

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'LLM returned invalid output.',
      )
    })
  })
})
