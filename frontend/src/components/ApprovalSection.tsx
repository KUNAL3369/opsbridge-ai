import { useEffect, useState } from 'react'
import {
  approveApproval,
  cancelApproval,
  createApproval,
  getApproval,
  listRequestApprovals,
  rejectApproval,
} from '../api/approvals'
import { ApiError } from '../api/client'
import { useOptionalAuth } from '../auth/AuthContext'
import { TERMINAL_STATUSES, type RequestStatus } from '../types/request'
import type {
  ApprovalDetail,
  ApprovalStatus,
  ApprovalSummary,
} from '../types/approval'
import type { WorkflowRunResponse } from '../types/workflow'

interface ApprovalSectionProps {
  requestId: string
  requestStatus: RequestStatus
  requestCreatedByUserId?: string | null
  latestWorkflowRun: WorkflowRunResponse | null
  onApprovalsChange?: (approvals: ApprovalSummary[]) => void
}

function approvalBadgeStyle(status: ApprovalStatus): string {
  switch (status) {
    case 'approved':
      return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
    case 'rejected':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-300'
    case 'cancelled':
      return 'border-slate-600 bg-slate-800 text-slate-300'
    case 'superseded':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-300'
    case 'pending':
    default:
      return 'border-sky-500/40 bg-sky-500/10 text-sky-300'
  }
}

function isWorkflowEligibleForApproval(
  run: WorkflowRunResponse | null,
): { eligible: boolean; reason: string | null } {
  if (!run) {
    return {
      eligible: false,
      reason:
        'Run the AI Operations Assistant workflow first to generate an eligible recommendation.',
    }
  }
  if (run.workflow_status !== 'completed') {
    return {
      eligible: false,
      reason: 'Only completed workflow runs can enter human approval.',
    }
  }
  if (run.recommendation_status !== 'recommended') {
    return {
      eligible: false,
      reason:
        'Only recommendations with status "recommended" can enter human approval.',
    }
  }
  if (
    run.evidence_status !== 'sufficient' ||
    run.retrieved_sources.length === 0 ||
    run.cited_source_chunk_ids.length === 0
  ) {
    return {
      eligible: false,
      reason:
        'Recommendation lacks sufficient retrieved knowledge and verified citations.',
    }
  }
  if (!run.human_review_required || !run.recommended_action) {
    return {
      eligible: false,
      reason: 'Workflow recommendation is missing required review metadata.',
    }
  }
  return { eligible: true, reason: null }
}

export function ApprovalSection({
  requestId,
  requestStatus,
  requestCreatedByUserId = null,
  latestWorkflowRun,
  onApprovalsChange,
}: ApprovalSectionProps) {
  const { user, hasPermission } = useOptionalAuth()
  const canCreateByRole = hasPermission('approval:create')
  const canDecideByRole = hasPermission('approval:decide')
  const canCancelByRole = hasPermission('approval:cancel')
  const isSelfApprovalBlocked = Boolean(
    user && requestCreatedByUserId && user.id === requestCreatedByUserId,
  )

  const [approvals, setApprovals] = useState<ApprovalSummary[]>([])
  const [selectedDetail, setSelectedDetail] = useState<ApprovalDetail | null>(
    null,
  )
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [comment, setComment] = useState('')

  const workflowRunId = latestWorkflowRun?.id ?? null

  useEffect(() => {
    let active = true

    listRequestApprovals(requestId)
      .then(async (res) => {
        if (!active) return
        setApprovals(res.items)
        onApprovalsChange?.(res.items)
        if (res.items.length > 0) {
          const detail = await getApproval(res.items[0].id)
          if (!active) return
          setSelectedDetail(detail)
        } else {
          setSelectedDetail(null)
        }
        setErrorMessage(null)
        setLoading(false)
      })
      .catch((error: unknown) => {
        if (!active) return
        setErrorMessage(
          error instanceof Error
            ? error.message
            : 'Unable to load human approvals.',
        )
        setLoading(false)
      })

    return () => {
      active = false
    }
  }, [requestId, workflowRunId, onApprovalsChange])

  async function refreshApprovals(preferredApprovalId?: string) {
    const res = await listRequestApprovals(requestId)
    setApprovals(res.items)
    onApprovalsChange?.(res.items)
    const targetId = preferredApprovalId ?? res.items[0]?.id
    if (targetId) {
      const detail = await getApproval(targetId)
      setSelectedDetail(detail)
    } else {
      setSelectedDetail(null)
    }
  }

  async function handleSelectApproval(approvalId: string) {
    setErrorMessage(null)
    try {
      const detail = await getApproval(approvalId)
      setSelectedDetail(detail)
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to load approval details.',
      )
    }
  }

  async function handleCreateApproval() {
    if (!latestWorkflowRun) return
    setSubmitting(true)
    setErrorMessage(null)
    try {
      const detail = await createApproval(requestId, {
        workflow_run_id: latestWorkflowRun.id,
      })
      setSelectedDetail(detail)
      await refreshApprovals(detail.id)
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Failed to create approval request.',
      )
      if (error instanceof ApiError && error.status === 409) {
        try {
          await refreshApprovals()
        } catch {
          // ignore secondary reload error
        }
      }
    } finally {
      setSubmitting(false)
    }
  }

  async function handleDecision(action: 'approve' | 'reject' | 'cancel') {
    if (!selectedDetail) return
    const trimmedComment = comment.trim()

    if (action === 'reject' && !trimmedComment) {
      setErrorMessage(
        'A decision comment is required when rejecting a recommendation.',
      )
      return
    }

    setSubmitting(true)
    setErrorMessage(null)
    try {
      let updated: ApprovalDetail
      if (action === 'approve') {
        updated = await approveApproval(selectedDetail.id, {
          comment: trimmedComment || undefined,
        })
      } else if (action === 'reject') {
        updated = await rejectApproval(selectedDetail.id, {
          comment: trimmedComment,
        })
      } else {
        updated = await cancelApproval(selectedDetail.id, {
          comment: trimmedComment || undefined,
        })
      }
      setComment('')
      setSelectedDetail(updated)
      await refreshApprovals(updated.id)
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Failed to record human decision.',
      )
      if (error instanceof ApiError && error.status === 409) {
        try {
          await refreshApprovals(selectedDetail.id)
        } catch {
          // ignore secondary reload error
        }
      }
    } finally {
      setSubmitting(false)
    }
  }

  const eligibility = isWorkflowEligibleForApproval(latestWorkflowRun)
  const isTerminalRequest = TERMINAL_STATUSES.has(requestStatus)
  const existingForCurrentWorkflow = latestWorkflowRun
    ? approvals.find((item) => item.workflow_run_id === latestWorkflowRun.id)
    : undefined
  const canCreateApproval =
    canCreateByRole &&
    eligibility.eligible &&
    !isTerminalRequest &&
    existingForCurrentWorkflow === undefined

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">Human Approval</h2>
          <p className="mt-1 text-sm text-slate-400">
            Explicit human review gate pinned to a specific workflow run.
            Approval records a decision only and executes no external changes.
          </p>
        </div>

        {canCreateApproval ? (
          <button
            type="button"
            disabled={submitting || loading}
            onClick={() => void handleCreateApproval()}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Creating Approval...' : 'Request Human Approval'}
          </button>
        ) : null}
      </div>

      {user ? (
        <div className="mt-4 rounded-lg border border-sky-500/30 bg-sky-500/10 px-4 py-2.5 text-xs text-sky-200">
          Verified session actor:{' '}
          <strong className="text-white">
            {user.display_name} ({user.email})
          </strong>{' '}
          — identity is derived and signed server-side.
        </div>
      ) : null}

      {errorMessage ? (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          {errorMessage}
        </div>
      ) : null}

      {isTerminalRequest && approvals.length === 0 ? (
        <p className="mt-4 text-xs text-slate-400">
          Approvals cannot be created because this request is in terminal status{' '}
          <span className="font-medium text-slate-200">{requestStatus}</span>.
        </p>
      ) : null}

      {!isTerminalRequest &&
      !eligibility.eligible &&
      approvals.length === 0 &&
      eligibility.reason ? (
        <p className="mt-4 text-xs text-slate-400">{eligibility.reason}</p>
      ) : null}

      {loading ? (
        <p className="mt-4 text-sm text-slate-400">
          Loading approval history...
        </p>
      ) : approvals.length === 0 ? (
        <p className="mt-4 text-sm text-slate-400">
          No human approval requests have been created for this operational
          request yet.
        </p>
      ) : (
        <div className="mt-5 space-y-5">
          {approvals.length > 1 ? (
            <div className="flex flex-wrap gap-2">
              {approvals.map((item) => {
                const isSelected = selectedDetail?.id === item.id
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void handleSelectApproval(item.id)}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                      isSelected
                        ? 'border-sky-400 bg-sky-500/20 text-sky-200'
                        : 'border-slate-700 bg-slate-950/60 text-slate-300 hover:border-slate-600'
                    }`}
                  >
                    {item.status.toUpperCase()} · {item.workflow_run_id.slice(0, 8)}
                  </button>
                )
              })}
            </div>
          ) : null}

          {selectedDetail ? (
            <div className="space-y-4 rounded-lg border border-slate-800 bg-slate-950/60 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span
                    className={`rounded-full border px-3 py-1 font-medium capitalize ${approvalBadgeStyle(
                      selectedDetail.status,
                    )}`}
                  >
                    Status: {selectedDetail.status}
                  </span>
                  <span className="text-slate-400">
                    Workflow Run: {selectedDetail.workflow_run_id}
                  </span>
                </div>
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                    selectedDetail.identity_verified
                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                      : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
                  }`}
                >
                  {selectedDetail.identity_verified
                    ? 'Verified Identity'
                    : 'Unverified Legacy Record'}
                </span>
              </div>

              {selectedDetail.workflow_run.recommended_action ? (
                <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3.5">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    Pinned AI Recommendation Under Review
                  </h3>
                  <p className="mt-1.5 text-sm text-slate-100">
                    {selectedDetail.workflow_run.recommended_action}
                  </p>
                  {selectedDetail.workflow_run.recommendation_rationale ? (
                    <p className="mt-1.5 text-xs text-slate-400">
                      {selectedDetail.workflow_run.recommendation_rationale}
                    </p>
                  ) : null}
                  {selectedDetail.workflow_run.evidence_summary ? (
                    <p className="mt-2 text-xs text-slate-300">
                      Evidence: {selectedDetail.workflow_run.evidence_summary}
                    </p>
                  ) : null}
                </div>
              ) : null}

              {selectedDetail.bound_tool_name ? (
                <div
                  className={`rounded-lg border p-3.5 text-xs ${
                    selectedDetail.bound_tool_risk === 'external_write'
                      ? 'border-rose-500/40 bg-rose-950/20 text-rose-100'
                      : 'border-amber-500/30 bg-amber-950/20 text-amber-100'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-semibold uppercase tracking-wide">
                      Exact Bound Operation ({selectedDetail.bound_tool_risk ?? 'bound'})
                    </h3>
                    <span className="rounded bg-slate-950/80 px-2 py-0.5 font-mono text-[11px]">
                      {selectedDetail.bound_tool_name}
                    </span>
                  </div>
                  {selectedDetail.bound_tool_risk === 'external_write' ? (
                    <p className="mt-1.5 text-rose-200">
                      REAL EXTERNAL ACTION: Approving authorizes this exact recipient,
                      message, and server sender identity. Modifying any argument
                      invalidates approval.
                    </p>
                  ) : null}
                  {selectedDetail.bound_provider_identity ? (
                    <p className="mt-1 text-slate-300">
                      Sender/Provider: <code>{selectedDetail.bound_provider_identity}</code>
                    </p>
                  ) : null}
                  {selectedDetail.bound_arguments ? (
                    <pre className="mt-2 overflow-x-auto rounded bg-slate-950 p-2 font-mono text-[11px] text-slate-200">
                      {JSON.stringify(selectedDetail.bound_arguments, null, 2)}
                    </pre>
                  ) : null}
                </div>
              ) : null}

              {selectedDetail.workflow_run.retrieved_sources.length > 0 ? (
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    Cited Supporting Sources
                  </h3>
                  <ul className="mt-2 space-y-1.5 text-xs text-slate-300">
                    {selectedDetail.workflow_run.retrieved_sources
                      .filter((src) =>
                        selectedDetail.workflow_run.cited_source_chunk_ids.includes(
                          src.chunk_id,
                        ),
                      )
                      .map((src) => (
                        <li
                          key={src.chunk_id}
                          className="rounded border border-slate-800 bg-slate-900/40 px-3 py-2"
                        >
                          <div className="flex flex-wrap justify-between gap-2 text-slate-200">
                            <span>
                              {src.document_title}
                              {src.page_number !== null
                                ? ` · Page ${src.page_number}`
                                : ''}
                            </span>
                            <span className="text-slate-400">
                              Vector similarity: {src.similarity.toFixed(3)}
                            </span>
                          </div>
                          <p className="mt-1 text-slate-400">{src.excerpt}</p>
                        </li>
                      ))}
                  </ul>
                </div>
              ) : null}

              {selectedDetail.status === 'pending' ? (
                <div className="space-y-3 border-t border-slate-800 pt-4">
                  {isSelfApprovalBlocked ? (
                    <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
                      Separation of duties: you submitted this request, so
                      another workspace Admin or Owner must approve it.
                    </div>
                  ) : null}

                  {canDecideByRole || canCancelByRole ? (
                    <>
                      <label className="block text-xs text-slate-300">
                        <span>Decision Comment (required for rejection)</span>
                        <input
                          type="text"
                          value={comment}
                          onChange={(event) => setComment(event.target.value)}
                          placeholder="Document decision rationale..."
                          disabled={submitting}
                          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                        />
                      </label>

                      <div className="flex flex-wrap gap-2.5">
                        {canDecideByRole ? (
                          <>
                            <button
                              type="button"
                              disabled={submitting || isSelfApprovalBlocked}
                              onClick={() => void handleDecision('approve')}
                              className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              Approve Recommendation
                            </button>
                            <button
                              type="button"
                              disabled={submitting}
                              onClick={() => void handleDecision('reject')}
                              className="rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-500 disabled:opacity-60"
                            >
                              Reject Recommendation
                            </button>
                          </>
                        ) : (
                          <span className="text-xs text-slate-400">
                            Admin or Owner role required to approve or reject.
                          </span>
                        )}

                        {canCancelByRole ? (
                          <button
                            type="button"
                            disabled={submitting}
                            onClick={() => void handleDecision('cancel')}
                            className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-700 disabled:opacity-60"
                          >
                            Cancel Approval
                          </button>
                        ) : null}
                      </div>
                    </>
                  ) : (
                    <p className="text-xs text-slate-400">
                      Read-only role: you do not have permission to act on
                      pending approvals.
                    </p>
                  )}
                </div>
              ) : (
                <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3.5 text-xs text-slate-300">
                  <p className="font-semibold text-slate-100">
                    Recorded Decision (Read-Only)
                  </p>
                  <p className="mt-1">
                    Reviewer:{' '}
                    {selectedDetail.decided_by ?? 'System / Superseded'} (
                    {selectedDetail.identity_verified
                      ? 'Verified'
                      : 'Unverified Legacy'}
                    )
                    {selectedDetail.decided_at
                      ? ` · ${new Date(selectedDetail.decided_at).toLocaleString()}`
                      : ''}
                  </p>
                  {selectedDetail.decision_comment ? (
                    <p className="mt-1 text-slate-400">
                      Comment: {selectedDetail.decision_comment}
                    </p>
                  ) : null}
                </div>
              )}

              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                  Immutable Audit History ({selectedDetail.audit_history.length})
                </h3>
                <ul className="mt-2 space-y-1.5 text-xs text-slate-300">
                  {selectedDetail.audit_history.map((entry) => (
                    <li
                      key={entry.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800/80 bg-slate-900/40 px-3 py-2"
                    >
                      <div>
                        <span className="font-semibold uppercase text-slate-100">
                          {entry.event_type}
                        </span>
                        {entry.actor_name ? (
                          <span className="ml-2 text-slate-400">
                            by {entry.actor_name} (
                            {entry.identity_verified
                              ? 'Verified'
                              : 'Unverified Legacy'}
                            )
                          </span>
                        ) : null}
                        {entry.comment ? (
                          <span className="ml-2 text-slate-300">
                            — {entry.comment}
                          </span>
                        ) : null}
                      </div>
                      <span className="text-slate-500">
                        {new Date(entry.created_at).toLocaleString()}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  )
}
