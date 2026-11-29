import { useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import {
  createExecution,
  getExecution,
  listRequestExecutions,
  listTools,
  markExecutionInterrupted,
} from '../api/executions'
import type { ApprovalSummary } from '../types/approval'
import { TERMINAL_STATUSES, type RequestStatus } from '../types/request'
import type {
  ExecutionDetail,
  ExecutionStatus,
  ExecutionSummary,
  ToolMetadata,
} from '../types/execution'

interface ExecutionSectionProps {
  requestId: string
  requestStatus: RequestStatus
  approvals: ApprovalSummary[]
}

type KeyOutcomeState =
  | 'idle'
  | 'uncertain_retryable'
  | 'conflict_blocked'
  | 'definitive_rejected'

const RETAIN_KEY_ERROR_CODES = new Set(['execution_in_progress'])
const DEFINITIVE_REJECTION_CODES = new Set([
  'approval_consumed',
  'stale_workflow',
  'terminal_request',
  'tool_disabled',
  'approval_not_approved',
  'approval_not_found',
  'workflow_ineligible',
  'invalid_tool_arguments',
  'invalid_idempotency_key',
  'request_not_found',
  'tool_not_found',
])

function getApiErrorCode(error: unknown): string | null {
  if (!(error instanceof ApiError)) {
    return null
  }
  const details = error.details
  if (
    details &&
    typeof details === 'object' &&
    'error_code' in details &&
    typeof (details as { error_code: unknown }).error_code === 'string'
  ) {
    return (details as { error_code: string }).error_code
  }
  return null
}

function generateIdempotencyKey(): string {
  if (
    typeof globalThis.crypto !== 'undefined' &&
    typeof globalThis.crypto.randomUUID === 'function'
  ) {
    return `exec-${globalThis.crypto.randomUUID()}`
  }
  return `exec-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

function executionBadgeStyle(status: ExecutionStatus): string {
  switch (status) {
    case 'succeeded':
      return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
    case 'failed':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-300'
    case 'interrupted':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-300'
    case 'running':
    default:
      return 'border-sky-500/40 bg-sky-500/10 text-sky-300'
  }
}

export function ExecutionSection({
  requestId,
  requestStatus,
  approvals,
}: ExecutionSectionProps) {
  const [tools, setTools] = useState<ToolMetadata[]>([])
  const [selectedToolName, setSelectedToolName] = useState<string>('')
  const [executions, setExecutions] = useState<ExecutionSummary[]>([])
  const [selectedDetail, setSelectedDetail] = useState<ExecutionDetail | null>(
    null,
  )
  const [loading, setLoading] = useState(true)
  const [executing, setExecuting] = useState(false)
  const [recovering, setRecovering] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [errorCode, setErrorCode] = useState<string | null>(null)

  // Form inputs
  const [executedBy, setExecutedBy] = useState('')
  const [userEmail, setUserEmail] = useState('')
  const [resourceName, setResourceName] = useState('')
  const [accessLevel, setAccessLevel] = useState<'read_only' | 'standard'>(
    'read_only',
  )
  const [durationHours, setDurationHours] = useState<number>(24)
  const [ticketReference, setTicketReference] = useState('')
  const [confirmWriteExecution, setConfirmWriteExecution] = useState(false)

  // Client-managed Idempotency-Key lifecycle state
  const [activeIdempotencyKey, setActiveIdempotencyKey] = useState<
    string | null
  >(null)
  const [keyOutcomeState, setKeyOutcomeState] = useState<KeyOutcomeState>('idle')
  const [abandonConfirmVisible, setAbandonConfirmVisible] = useState(false)

  // Manual recovery form
  const [recoveryOperator, setRecoveryOperator] = useState('')
  const [recoveryComment, setRecoveryComment] = useState('')
  const [confirmProcessInactive, setConfirmProcessInactive] = useState(false)

  useEffect(() => {
    let active = true

    Promise.all([listTools(), listRequestExecutions(requestId)])
      .then(async ([toolList, execRes]) => {
        if (!active) return
        setTools(toolList)
        setSelectedToolName((prev) => prev || toolList[0]?.name || '')
        setExecutions(execRes.items)
        if (execRes.items.length > 0) {
          const detail = await getExecution(execRes.items[0].id)
          if (!active) return
          setSelectedDetail(detail)
        } else {
          setSelectedDetail(null)
        }
        setErrorMessage(null)
        setErrorCode(null)
        setLoading(false)
      })
      .catch((error: unknown) => {
        if (!active) return
        setErrorMessage(
          error instanceof Error
            ? error.message
            : 'Unable to load execution tools or history.',
        )
        setLoading(false)
      })

    return () => {
      active = false
    }
  }, [requestId])

  const selectedTool =
    tools.find((item) => item.name === selectedToolName) ?? null

  const consumedApprovalIds = new Set(
    executions
      .map((item) => item.approval_id)
      .filter((id): id is string => Boolean(id)),
  )
  const eligibleApproval = approvals.find(
    (item) =>
      item.status === 'approved' && !consumedApprovalIds.has(item.id),
  )

  const isTerminalRequest = TERMINAL_STATUSES.has(requestStatus)

  function buildArguments(): Record<string, unknown> {
    if (!selectedTool) return {}
    if (selectedTool.name === 'check_user_access') {
      return {
        user_email: userEmail.trim(),
        resource_name: resourceName.trim(),
      }
    }
    if (selectedTool.name === 'provision_test_access') {
      return {
        user_email: userEmail.trim(),
        resource_name: resourceName.trim(),
        access_level: accessLevel,
        duration_hours: durationHours,
      }
    }
    return {
      user_email: userEmail.trim(),
      ...(ticketReference.trim()
        ? { ticket_reference: ticketReference.trim() }
        : {}),
    }
  }

  async function refreshExecutions(preferredExecutionId?: string) {
    const res = await listRequestExecutions(requestId)
    setExecutions(res.items)
    const targetId = preferredExecutionId ?? res.items[0]?.id
    if (targetId) {
      const detail = await getExecution(targetId)
      setSelectedDetail(detail)
    } else {
      setSelectedDetail(null)
    }
  }

  function handleParameterChange(updater: () => void) {
    updater()
    if (keyOutcomeState !== 'uncertain_retryable') {
      setActiveIdempotencyKey(null)
      setKeyOutcomeState('idle')
      setErrorMessage(null)
      setErrorCode(null)
    }
  }

  async function handleExecuteTool() {
    if (!selectedTool) return
    if (selectedTool.requires_approval && !eligibleApproval) {
      setErrorMessage(
        'An approved, unconsumed human approval is required for simulated write tools.',
      )
      setErrorCode('approval_not_approved')
      return
    }
    if (selectedTool.requires_approval && !confirmWriteExecution) {
      setErrorMessage(
        'Confirm the simulated write execution acknowledgement before running.',
      )
      return
    }

    let keyToSend = activeIdempotencyKey
    if (!keyToSend || keyOutcomeState === 'definitive_rejected') {
      keyToSend = generateIdempotencyKey()
      setActiveIdempotencyKey(keyToSend)
    }

    setExecuting(true)
    setErrorMessage(null)
    setErrorCode(null)
    setAbandonConfirmVisible(false)

    try {
      const result = await createExecution(requestId, keyToSend, {
        tool_name: selectedTool.name,
        approval_id: selectedTool.requires_approval
          ? eligibleApproval?.id ?? null
          : undefined,
        arguments: buildArguments(),
        executed_by: executedBy.trim() || undefined,
      })
      // Confirmed terminal result (200/201) -> clear retained key
      setActiveIdempotencyKey(null)
      setKeyOutcomeState('idle')
      setConfirmWriteExecution(false)
      setSelectedDetail(result)
      await refreshExecutions(result.id)
    } catch (error) {
      const code = getApiErrorCode(error)
      const status = error instanceof ApiError ? error.status : 0
      setErrorCode(code)
      setErrorMessage(
        error instanceof Error ? error.message : 'Tool execution failed.',
      )

      if (
        (code !== null && RETAIN_KEY_ERROR_CODES.has(code)) ||
        status === 0 ||
        status >= 500
      ) {
        // Uncertain network error, 5xx, or execution_in_progress: retain exact key
        setActiveIdempotencyKey(keyToSend)
        setKeyOutcomeState('uncertain_retryable')
      } else if (code === 'idempotency_conflict') {
        // Never silently regenerate a key on idempotency fingerprint mismatch
        setKeyOutcomeState('conflict_blocked')
      } else if (
        (code !== null && DEFINITIVE_REJECTION_CODES.has(code)) ||
        status === 404 ||
        status === 422 ||
        status === 409
      ) {
        setActiveIdempotencyKey(null)
        setKeyOutcomeState('definitive_rejected')
      } else {
        setActiveIdempotencyKey(keyToSend)
        setKeyOutcomeState('uncertain_retryable')
      }
    } finally {
      setExecuting(false)
    }
  }

  function handleConfirmAbandonUnresolved() {
    setActiveIdempotencyKey(null)
    setKeyOutcomeState('idle')
    setAbandonConfirmVisible(false)
    setErrorMessage(null)
    setErrorCode(null)
  }

  async function handleSelectExecution(executionId: string) {
    setErrorMessage(null)
    setErrorCode(null)
    try {
      const detail = await getExecution(executionId)
      setSelectedDetail(detail)
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to load execution details.',
      )
    }
  }

  async function handleMarkInterrupted() {
    if (!selectedDetail) return
    if (!recoveryOperator.trim() || !recoveryComment.trim()) {
      setErrorMessage(
        'Operator label and explanation comment are required to mark an execution interrupted.',
      )
      return
    }
    if (!confirmProcessInactive) {
      setErrorMessage(
        'You must confirm that the original execution process is no longer active.',
      )
      return
    }

    setRecovering(true)
    setErrorMessage(null)
    setErrorCode(null)
    try {
      const updated = await markExecutionInterrupted(selectedDetail.id, {
        operator_name: recoveryOperator.trim(),
        comment: recoveryComment.trim(),
        confirm_process_inactive: true,
      })
      setRecoveryComment('')
      setConfirmProcessInactive(false)
      setSelectedDetail(updated)
      await refreshExecutions(updated.id)
    } catch (error) {
      setErrorCode(getApiErrorCode(error))
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Failed to mark execution interrupted.',
      )
    } finally {
      setRecovering(false)
    }
  }

  const writeBlockedNoApproval = Boolean(
    selectedTool?.requires_approval && !eligibleApproval,
  )
  const inputsDisabled =
    executing || keyOutcomeState === 'uncertain_retryable'

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Controlled Tool Execution
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            Execute statically registered simulated IT operations tools with
            backend-enforced authorization, idempotency, and audit logging.
          </p>
        </div>
      </div>

      <div className="mt-4 space-y-2">
        <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 px-4 py-2.5 text-xs text-sky-200">
          Simulated tools only — no real external systems, accounts, permissions,
          or credentials are created or modified.
        </div>
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          Single-workspace MVP notice: executing operator attribution is an
          unverified self-reported label (identity_verified = false).
        </div>
      </div>

      {errorMessage ? (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          <p>{errorMessage}</p>
          {errorCode ? (
            <p className="mt-1 text-xs text-rose-300">Error code: {errorCode}</p>
          ) : null}
        </div>
      ) : null}

      {keyOutcomeState === 'uncertain_retryable' && activeIdempotencyKey ? (
        <div className="mt-4 rounded-lg border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-200">
          <p className="font-medium">
            Retaining Idempotency-Key ({activeIdempotencyKey}) for safe retry.
          </p>
          <p className="mt-1 text-amber-300/90">
            Retry uses the same Idempotency-Key so the backend will not
            double-execute.
          </p>
          {!abandonConfirmVisible ? (
            <button
              type="button"
              onClick={() => setAbandonConfirmVisible(true)}
              className="mt-2 rounded border border-amber-500/40 px-2.5 py-1 text-xs text-amber-100 hover:bg-amber-500/20"
            >
              Abandon Unresolved Attempt
            </button>
          ) : (
            <div className="mt-2 rounded border border-rose-500/40 bg-rose-950/40 p-2.5 text-rose-200">
              <p>
                Warning: The original execution attempt may remain unresolved or
                already committed on the server and will not be undone. Confirm
                clearing the retained Idempotency-Key?
              </p>
              <div className="mt-2 flex gap-2">
                <button
                  type="button"
                  onClick={handleConfirmAbandonUnresolved}
                  className="rounded bg-rose-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-rose-500"
                >
                  Confirm Abandon Key
                </button>
                <button
                  type="button"
                  onClick={() => setAbandonConfirmVisible(false)}
                  className="rounded border border-slate-600 px-2.5 py-1 text-xs text-slate-200"
                >
                  Keep Key for Retry
                </button>
              </div>
            </div>
          )}
        </div>
      ) : null}

      {loading ? (
        <p className="mt-4 text-sm text-slate-400">
          Loading tool registry and execution history...
        </p>
      ) : (
        <div className="mt-5 space-y-6">
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
            <div className="grid gap-4 md:grid-cols-2">
              <label className="block text-xs text-slate-300">
                <span>Select Registered Tool</span>
                <select
                  aria-label="Registered Tool"
                  value={selectedToolName}
                  disabled={inputsDisabled}
                  onChange={(event) => {
                    const nextName = event.target.value
                    handleParameterChange(() => {
                      setSelectedToolName(nextName)
                      setConfirmWriteExecution(false)
                    })
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
                >
                  {tools.map((tool) => (
                    <option key={tool.name} value={tool.name}>
                      {tool.name} ({tool.risk_classification})
                    </option>
                  ))}
                </select>
              </label>

              <label className="block text-xs text-slate-300">
                <span>Executing Operator (unverified MVP)</span>
                <input
                  type="text"
                  value={executedBy}
                  disabled={inputsDisabled}
                  onChange={(event) =>
                    handleParameterChange(() => setExecutedBy(event.target.value))
                  }
                  placeholder="e.g. ops-engineer-alice"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                />
              </label>
            </div>

            {selectedTool ? (
              <div className="mt-4 space-y-4">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span
                    className={`rounded-full border px-2.5 py-0.5 font-medium ${
                      selectedTool.risk_classification === 'simulated_write'
                        ? 'border-amber-500/40 bg-amber-500/10 text-amber-300'
                        : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    }`}
                  >
                    Risk: {selectedTool.risk_classification}
                  </span>
                  <span className="rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-slate-300">
                    v{selectedTool.version}
                  </span>
                  <span className="text-slate-400">
                    {selectedTool.description}
                  </span>
                </div>

                {selectedTool.requires_approval ? (
                  eligibleApproval ? (
                    <p className="text-xs text-emerald-300">
                      Eligible approved authorization ready: Approval{' '}
                      {eligibleApproval.id.slice(0, 8)} (Workflow{' '}
                      {eligibleApproval.workflow_run_id.slice(0, 8)}).
                    </p>
                  ) : (
                    <p className="text-xs text-amber-300">
                      Approval required: No unconsumed approved decision exists
                      for this request. Approve an eligible workflow
                      recommendation above before executing write tools.
                    </p>
                  )
                ) : (
                  <p className="text-xs text-slate-400">
                    Read-only tool: executes without consuming human approvals
                    while recording full execution and audit logs.
                  </p>
                )}

                <div className="grid gap-3 md:grid-cols-2">
                  <label className="block text-xs text-slate-300">
                    <span>User Email</span>
                    <input
                      type="email"
                      value={userEmail}
                      disabled={inputsDisabled}
                      onChange={(event) =>
                        handleParameterChange(() =>
                          setUserEmail(event.target.value),
                        )
                      }
                      placeholder="analyst@example.com"
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                    />
                  </label>

                  {selectedTool.name !== 'reset_test_password' ? (
                    <label className="block text-xs text-slate-300">
                      <span>Resource Name</span>
                      <input
                        type="text"
                        value={resourceName}
                        disabled={inputsDisabled}
                        onChange={(event) =>
                          handleParameterChange(() =>
                            setResourceName(event.target.value),
                          )
                        }
                        placeholder="analytics-pg-replica"
                        className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                      />
                    </label>
                  ) : (
                    <label className="block text-xs text-slate-300">
                      <span>Ticket Reference (optional)</span>
                      <input
                        type="text"
                        value={ticketReference}
                        disabled={inputsDisabled}
                        onChange={(event) =>
                          handleParameterChange(() =>
                            setTicketReference(event.target.value),
                          )
                        }
                        placeholder="INC-1042"
                        className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                      />
                    </label>
                  )}

                  {selectedTool.name === 'provision_test_access' ? (
                    <>
                      <label className="block text-xs text-slate-300">
                        <span>Access Level</span>
                        <select
                          aria-label="Access Level"
                          value={accessLevel}
                          disabled={inputsDisabled}
                          onChange={(event) =>
                            handleParameterChange(() =>
                              setAccessLevel(
                                event.target.value as 'read_only' | 'standard',
                              ),
                            )
                          }
                          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
                        >
                          <option value="read_only">read_only</option>
                          <option value="standard">standard</option>
                        </select>
                      </label>

                      <label className="block text-xs text-slate-300">
                        <span>Duration Hours (1-720)</span>
                        <input
                          type="number"
                          min={1}
                          max={720}
                          value={durationHours}
                          disabled={inputsDisabled}
                          onChange={(event) =>
                            handleParameterChange(() =>
                              setDurationHours(Number(event.target.value)),
                            )
                          }
                          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
                        />
                      </label>
                    </>
                  ) : null}
                </div>

                {selectedTool.requires_approval && eligibleApproval ? (
                  <label className="flex items-center gap-2 text-xs text-slate-200">
                    <input
                      type="checkbox"
                      checked={confirmWriteExecution}
                      disabled={inputsDisabled}
                      onChange={(event) =>
                        setConfirmWriteExecution(event.target.checked)
                      }
                    />
                    <span>
                      I confirm executing simulated write tool{' '}
                      <strong>{selectedTool.name}</strong> and consuming
                      approval {eligibleApproval.id.slice(0, 8)} once.
                    </span>
                  </label>
                ) : null}

                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    disabled={
                      executing ||
                      isTerminalRequest ||
                      writeBlockedNoApproval ||
                      keyOutcomeState === 'conflict_blocked' ||
                      !selectedTool.enabled ||
                      (selectedTool.requires_approval && !confirmWriteExecution)
                    }
                    onClick={() => void handleExecuteTool()}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {executing
                      ? 'Executing...'
                      : keyOutcomeState === 'uncertain_retryable'
                        ? 'Retry With Same Idempotency Key'
                        : selectedTool.requires_approval
                          ? 'Execute Simulated Write Tool'
                          : 'Run Read-Only Diagnostic Tool'}
                  </button>
                  {isTerminalRequest ? (
                    <span className="text-xs text-slate-400">
                      New executions are disabled because request status is{' '}
                      {requestStatus}.
                    </span>
                  ) : null}
                </div>
              </div>
            ) : null}
          </div>

          <div>
            <h3 className="text-sm font-semibold text-white">
              Execution History ({executions.length})
            </h3>
            {executions.length === 0 ? (
              <p className="mt-2 text-xs text-slate-400">
                No controlled tool executions recorded for this request yet.
              </p>
            ) : (
              <div className="mt-3 space-y-4">
                {executions.length > 1 ? (
                  <div className="flex flex-wrap gap-2">
                    {executions.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => void handleSelectExecution(item.id)}
                        className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${
                          selectedDetail?.id === item.id
                            ? 'border-sky-400 bg-sky-500/20 text-sky-200'
                            : 'border-slate-700 bg-slate-950/60 text-slate-300'
                        }`}
                      >
                        {item.tool_name} · {item.status}
                      </button>
                    ))}
                  </div>
                ) : null}

                {selectedDetail ? (
                  <div className="space-y-3 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-full border px-2.5 py-0.5 font-medium capitalize ${executionBadgeStyle(
                            selectedDetail.status,
                          )}`}
                        >
                          Status: {selectedDetail.status}
                        </span>
                        <span className="font-medium text-slate-200">
                          {selectedDetail.tool_name} ({selectedDetail.tool_risk})
                        </span>
                        {selectedDetail.duration_ms !== null ? (
                          <span className="text-slate-400">
                            {selectedDetail.duration_ms} ms
                          </span>
                        ) : null}
                      </div>
                      <span className="text-slate-400">
                        Identity verified:{' '}
                        {selectedDetail.identity_verified
                          ? 'Yes'
                          : 'No (unverified MVP)'}
                      </span>
                    </div>

                    {selectedDetail.output_payload ? (
                      <div className="rounded border border-slate-800 bg-slate-900/50 p-3">
                        <p className="font-semibold text-slate-200">
                          Simulated Output
                        </p>
                        <pre className="mt-1 whitespace-pre-wrap text-slate-300">
                          {JSON.stringify(
                            selectedDetail.output_payload,
                            null,
                            2,
                          )}
                        </pre>
                      </div>
                    ) : null}

                    {selectedDetail.error_message ? (
                      <div className="rounded border border-rose-500/30 bg-rose-950/30 p-3 text-rose-200">
                        <p className="font-semibold">
                          Error ({selectedDetail.error_code ?? 'error'})
                        </p>
                        <p className="mt-1">{selectedDetail.error_message}</p>
                      </div>
                    ) : null}

                    {selectedDetail.recovery_eligible ? (
                      <div className="space-y-2 rounded border border-amber-500/40 bg-amber-950/30 p-3 text-amber-200">
                        <p className="font-semibold">
                          Stale Running Execution Detected (Recovery Eligible)
                        </p>
                        <p>
                          Elapsed time exceeds the stale threshold, but timestamp
                          age alone does not prove the backend process exited.
                          Verify the original process is inactive before marking
                          interrupted.
                        </p>
                        <div className="grid gap-2 md:grid-cols-2">
                          <input
                            type="text"
                            value={recoveryOperator}
                            onChange={(event) =>
                              setRecoveryOperator(event.target.value)
                            }
                            placeholder="Operator label (unverified)"
                            className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                          />
                          <input
                            type="text"
                            value={recoveryComment}
                            onChange={(event) =>
                              setRecoveryComment(event.target.value)
                            }
                            placeholder="Recovery verification comment"
                            className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                          />
                        </div>
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={confirmProcessInactive}
                            onChange={(event) =>
                              setConfirmProcessInactive(event.target.checked)
                            }
                          />
                          <span>
                            I have verified the original execution process is no
                            longer active.
                          </span>
                        </label>
                        <button
                          type="button"
                          disabled={recovering}
                          onClick={() => void handleMarkInterrupted()}
                          className="rounded bg-amber-600 px-3 py-1.5 font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                        >
                          {recovering
                            ? 'Marking Interrupted...'
                            : 'Mark Execution Interrupted'}
                        </button>
                      </div>
                    ) : null}

                    <div>
                      <p className="font-semibold uppercase tracking-wide text-slate-400">
                        Execution Audit History (
                        {selectedDetail.audit_history.length})
                      </p>
                      <ul className="mt-1.5 space-y-1">
                        {selectedDetail.audit_history.map((entry) => (
                          <li
                            key={entry.id}
                            className="flex flex-wrap justify-between gap-2 rounded border border-slate-800 bg-slate-900/40 px-2.5 py-1.5"
                          >
                            <span>
                              <strong className="uppercase text-slate-100">
                                {entry.event_type}
                              </strong>
                              {entry.actor_name ? (
                                <span className="ml-2 text-slate-400">
                                  by {entry.actor_name} (unverified)
                                </span>
                              ) : null}
                              {entry.message ? (
                                <span className="ml-2 text-slate-300">
                                  — {entry.message}
                                </span>
                              ) : null}
                            </span>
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
        </div>
      )}
    </div>
  )
}
