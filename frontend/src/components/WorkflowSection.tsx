import { useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { useOptionalAuth } from '../auth/AuthContext'
import {
  getLatestRequestWorkflow,
  runRequestWorkflow,
} from '../api/workflow'
import type {
  WorkflowEvidenceStatus,
  WorkflowRecommendationStatus,
  WorkflowRunResponse,
} from '../types/workflow'

interface WorkflowSectionProps {
  requestId: string
  onWorkflowRunChange?: (run: WorkflowRunResponse | null) => void
}

function evidenceBadgeStyle(status: WorkflowEvidenceStatus | null): string {
  switch (status) {
    case 'sufficient':
      return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
    case 'conflicting':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-300'
    case 'insufficient':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-300'
    default:
      return 'border-slate-700 bg-slate-800 text-slate-300'
  }
}

function recommendationBadgeStyle(
  status: WorkflowRecommendationStatus | null,
): string {
  switch (status) {
    case 'recommended':
      return 'border-sky-500/40 bg-sky-500/10 text-sky-300'
    case 'escalate_review':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-300'
    case 'needs_more_info':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-300'
    default:
      return 'border-slate-700 bg-slate-800 text-slate-300'
  }
}

function formatEnumLabel(value: string | null): string {
  if (!value) {
    return 'Not available'
  }
  return value.replace(/_/g, ' ')
}

export function WorkflowSection({
  requestId,
  onWorkflowRunChange,
}: WorkflowSectionProps) {
  const { hasPermission } = useOptionalAuth()
  const canRunWorkflow = hasPermission('workflow:run')
  const [workflowRun, setWorkflowRun] = useState<WorkflowRunResponse | null>(null)
  const [initialLoading, setInitialLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [topK, setTopK] = useState<number>(5)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  useEffect(() => {
    let active = true

    getLatestRequestWorkflow(requestId)
      .then((run) => {
        if (!active) {
          return
        }
        setWorkflowRun(run)
        onWorkflowRunChange?.(run)
        setErrorMessage(null)
        setInitialLoading(false)
      })
      .catch((error: unknown) => {
        if (!active) {
          return
        }
        if (error instanceof ApiError && error.status === 404) {
          setWorkflowRun(null)
          onWorkflowRunChange?.(null)
          setErrorMessage(null)
        } else {
          setErrorMessage(
            error instanceof Error
              ? error.message
              : 'Unable to load latest workflow run.',
          )
        }
        setInitialLoading(false)
      })

    return () => {
      active = false
    }
  }, [requestId, onWorkflowRunChange])

  async function handleRunWorkflow() {
    setRunning(true)
    setErrorMessage(null)
    try {
      const result = await runRequestWorkflow(requestId, { top_k: topK })
      setWorkflowRun(result)
      onWorkflowRunChange?.(result)
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Failed to execute AI operations assistant workflow.',
      )
      try {
        const latest = await getLatestRequestWorkflow(requestId)
        setWorkflowRun(latest)
        onWorkflowRunChange?.(latest)
      } catch {
        // Keep current view if reloading fails
      }
    } finally {
      setRunning(false)
    }
  }

  const citedIds = new Set(workflowRun?.cited_source_chunk_ids ?? [])

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">
            AI Operations Assistant
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            LangGraph workflow combining request understanding and grounded internal
            knowledge retrieval. Recommendations do not modify request fields or
            execute actions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-slate-300">
            <span>Sources</span>
            <select
              aria-label="Sources top k"
              value={topK}
              onChange={(event) => setTopK(Number(event.target.value))}
              disabled={running}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
            >
              <option value={3}>Top 3</option>
              <option value={5}>Top 5</option>
              <option value={10}>Top 10</option>
            </select>
          </label>

          {canRunWorkflow ? (
            <button
              type="button"
              onClick={() => void handleRunWorkflow()}
              disabled={running || initialLoading}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {running
                ? 'Running Workflow...'
                : workflowRun
                  ? 'Re-run AI Operations Assistant'
                  : 'Run AI Operations Assistant'}
            </button>
          ) : (
            <span className="rounded-lg border border-slate-700 bg-slate-800/60 px-3 py-1.5 text-xs text-slate-400">
              Read-only role (cannot run workflow)
            </span>
          )}
        </div>
      </div>

      {errorMessage ? (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          {errorMessage}
        </div>
      ) : null}

      {initialLoading ? (
        <p className="mt-4 text-sm text-slate-400">
          Loading latest workflow run...
        </p>
      ) : !workflowRun ? (
        <p className="mt-4 text-sm text-slate-400">
          No operations assistant workflow run has been executed for this request yet.
        </p>
      ) : (
        <div className="mt-5 space-y-5">
          {workflowRun.human_review_required ? (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs font-medium text-amber-200">
              Human review required — AI provides grounded recommendations only and
              never executes operational changes automatically.
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full border border-slate-700 bg-slate-800 px-3 py-1 font-medium capitalize text-slate-200">
              Run: {formatEnumLabel(workflowRun.workflow_status)}
            </span>
            {workflowRun.evidence_status ? (
              <span
                className={`rounded-full border px-3 py-1 font-medium capitalize ${evidenceBadgeStyle(
                  workflowRun.evidence_status,
                )}`}
              >
                Evidence: {formatEnumLabel(workflowRun.evidence_status)}
              </span>
            ) : null}
            {workflowRun.recommendation_status ? (
              <span
                className={`rounded-full border px-3 py-1 font-medium capitalize ${recommendationBadgeStyle(
                  workflowRun.recommendation_status,
                )}`}
              >
                Disposition: {formatEnumLabel(workflowRun.recommendation_status)}
              </span>
            ) : null}
          </div>

          {workflowRun.workflow_status === 'failed' && workflowRun.error_message ? (
            <div className="rounded-lg border border-rose-500/30 bg-rose-950/30 p-4 text-sm text-rose-200">
              <p className="font-medium">Workflow run failed</p>
              <p className="mt-1">{workflowRun.error_message}</p>
            </div>
          ) : null}

          {workflowRun.recommended_action ? (
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-4">
              <h3 className="text-sm font-semibold text-white">
                Recommended Next Step
              </h3>
              <p className="mt-1.5 text-sm text-slate-100">
                {workflowRun.recommended_action}
              </p>
              {workflowRun.recommendation_rationale ? (
                <p className="mt-2 text-xs text-slate-400">
                  {workflowRun.recommendation_rationale}
                </p>
              ) : null}
            </div>
          ) : null}

          <div className="grid gap-4 md:grid-cols-2">
            {workflowRun.analysis_summary ? (
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                  Request Understanding
                </h3>
                <p className="mt-2 text-sm text-slate-200">
                  {workflowRun.analysis_summary}
                </p>
                <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-400">
                  <span>
                    Category: {formatEnumLabel(workflowRun.suggested_category)}
                  </span>
                  <span>
                    Priority: {formatEnumLabel(workflowRun.suggested_priority)}
                  </span>
                </div>
              </div>
            ) : null}

            {workflowRun.evidence_summary ? (
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                  Evidence Assessment
                </h3>
                <p className="mt-2 text-sm text-slate-200">
                  {workflowRun.evidence_summary}
                </p>
              </div>
            ) : null}
          </div>

          <div>
            <h3 className="text-sm font-semibold text-white">
              Retrieved Knowledge Sources ({workflowRun.retrieved_sources.length})
            </h3>
            {workflowRun.retrieved_sources.length === 0 ? (
              <p className="mt-2 text-xs text-slate-400">
                No internal knowledge chunks matched this request.
              </p>
            ) : (
              <ul className="mt-2 space-y-2.5">
                {workflowRun.retrieved_sources.map((source) => {
                  const isCited = citedIds.has(source.chunk_id)
                  return (
                    <li
                      key={source.chunk_id}
                      className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-slate-100">
                            {source.document_title}
                          </span>
                          <span className="text-slate-400">
                            Chunk #{source.chunk_index + 1}
                          </span>
                          {source.page_number !== null ? (
                            <span className="text-slate-400">
                              Page {source.page_number}
                            </span>
                          ) : null}
                          {isCited ? (
                            <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-indigo-300">
                              Cited
                            </span>
                          ) : null}
                        </div>
                        <span className="text-slate-400">
                          Vector similarity: {source.similarity.toFixed(3)}
                        </span>
                      </div>
                      <p className="mt-2 whitespace-pre-wrap text-xs text-slate-300">
                        {source.excerpt}
                      </p>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
