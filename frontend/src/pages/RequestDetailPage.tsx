import { useEffect, useState } from 'react'
import { analyzeRequest, getRequest, updateRequest } from '../api/requests'
import { useOptionalAuth } from '../auth/AuthContext'
import { ApprovalSection } from '../components/ApprovalSection'
import { ExecutionSection } from '../components/ExecutionSection'
import { PriorityBadge, StatusBadge } from '../components/StatusBadge'
import { WorkflowPipeline } from '../components/WorkflowPipeline'
import { WorkflowSection } from '../components/WorkflowSection'
import type { ApprovalSummary } from '../types/approval'
import type { WorkflowRunResponse } from '../types/workflow'
import {
  AI_ANALYSIS_STATUS_LABELS,
  ALLOWED_STATUS_TRANSITIONS,
  CATEGORY_LABELS,
  PRIORITY_LABELS,
  REQUEST_CATEGORIES,
  REQUEST_PRIORITIES,
  STATUS_LABELS,
  TERMINAL_STATUSES,
  type AIAnalysisStatus,
  type OperationalRequest,
  type RequestCategory,
  type RequestPriority,
  type RequestStatus,
  type RequestUpdateInput,
} from '../types/request'

interface RequestDetailPageProps {
  requestId: string
  initialNotice?: string | null
  onNavigate: (path: string) => void
}

const AI_STATUS_STYLES: Record<AIAnalysisStatus, string> = {
  not_started: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
  completed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  failed: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString()
}

export function RequestDetailPage({
  requestId,
  initialNotice = null,
  onNavigate,
}: RequestDetailPageProps) {
  const { hasPermission } = useOptionalAuth()
  const canUpdateRequest = hasPermission('request:update')
  const canAnalyzeRequest = hasPermission('request:analyze')
  const [record, setRecord] = useState<OperationalRequest | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState<RequestCategory>('access_request')
  const [priority, setPriority] = useState<RequestPriority>('medium')
  const [status, setStatus] = useState<RequestStatus>('submitted')

  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(initialNotice)

  const [analyzing, setAnalyzing] = useState(false)
  const [analysisError, setAnalysisError] = useState<string | null>(null)
  const [latestWorkflowRun, setLatestWorkflowRun] =
    useState<WorkflowRunResponse | null>(null)
  const [approvals, setApprovals] = useState<ApprovalSummary[]>([])

  const syncFormState = (data: OperationalRequest) => {
    setRecord(data)
    setTitle(data.title)
    setDescription(data.description)
    setCategory(data.category)
    setPriority(data.priority)
    setStatus(data.status)
  }

  useEffect(() => {
    let active = true
    getRequest(requestId)
      .then((data) => {
        if (!active) return
        syncFormState(data)
        setLoadError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setLoadError(
          err instanceof Error
            ? err.message
            : 'Failed to load request details.',
        )
        setLoading(false)
      })

    return () => {
      active = false
    }
  }, [requestId])

  const handleUpdate = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!record) return

    setSaveError(null)
    setNotice(null)

    const trimmedTitle = title.trim()
    const trimmedDescription = description.trim()
    if (!trimmedTitle || !trimmedDescription) {
      setSaveError('Title and description cannot be empty.')
      return
    }

    const payload: RequestUpdateInput = {}
    if (trimmedTitle !== record.title) payload.title = trimmedTitle
    if (trimmedDescription !== record.description) {
      payload.description = trimmedDescription
    }
    if (category !== record.category) payload.category = category
    if (priority !== record.priority) payload.priority = priority
    if (status !== record.status) payload.status = status

    if (Object.keys(payload).length === 0) {
      setSaveError('No changes to save.')
      return
    }

    setSaving(true)
    try {
      const updated = await updateRequest(record.id, payload)
      syncFormState(updated)
      setNotice('Request updated successfully.')
    } catch (err) {
      setSaveError(
        err instanceof Error ? err.message : 'Failed to update request.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleAnalyze = async () => {
    if (!record) return
    setAnalyzing(true)
    setAnalysisError(null)

    try {
      const updated = await analyzeRequest(record.id)
      setRecord(updated)
    } catch (err) {
      setAnalysisError(
        err instanceof Error ? err.message : 'AI analysis failed.',
      )
      setRecord((prev) =>
        prev ? { ...prev, ai_analysis_status: 'failed' } : prev,
      )
    } finally {
      setAnalyzing(false)
    }
  }

  if (loading) {
    return (
      <div
        role="status"
        className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-300"
      >
        Loading request details...
      </div>
    )
  }

  if (loadError || !record) {
    return (
      <div
        role="alert"
        className="mx-auto max-w-2xl rounded-xl border border-rose-500/40 bg-rose-950/40 p-6 text-sm text-rose-200"
      >
        <p className="font-semibold">Unable to load request</p>
        <p className="mt-1 text-rose-300">{loadError ?? 'Request not found.'}</p>
        <button
          type="button"
          onClick={() => onNavigate('/requests')}
          className="mt-4 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-100 hover:bg-slate-700"
        >
          Back to Requests
        </button>
      </div>
    )
  }

  const isTerminal = TERMINAL_STATUSES.has(record.status)
  const permittedNextStatuses = ALLOWED_STATUS_TRANSITIONS[record.status]
  const selectableStatuses: RequestStatus[] = [
    record.status,
    ...permittedNextStatuses,
  ]

  const hasSavedAnalysis = record.ai_summary !== null
  const analyzeButtonLabel = analyzing
    ? 'Analyzing...'
    : record.ai_analysis_status === 'failed' || analysisError !== null
      ? 'Retry Analysis'
      : record.ai_analysis_status === 'completed'
        ? 'Re-analyze with AI'
        : 'Analyze with AI'

  return (
    <section className="mx-auto max-w-3xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => onNavigate('/requests')}
          className="text-sm font-medium text-sky-400 hover:text-sky-300"
        >
          &larr; Back to Requests
        </button>
        <div className="flex items-center gap-2">
          <PriorityBadge priority={record.priority} />
          <StatusBadge status={record.status} />
        </div>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-xl border border-emerald-500/40 bg-emerald-950/40 p-4 text-sm text-emerald-200"
        >
          {notice}
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <p className="font-mono text-xs text-slate-400">ID: {record.id}</p>
        <h1 className="mt-2 text-2xl font-bold text-white">{record.title}</h1>
        <p className="mt-4 whitespace-pre-wrap text-sm leading-relaxed text-slate-300">
          {record.description}
        </p>

        <dl className="mt-6 grid gap-4 border-t border-slate-800 pt-4 text-xs sm:grid-cols-2">
          <div>
            <dt className="text-slate-400">Category</dt>
            <dd className="mt-1 font-medium text-slate-200">
              {CATEGORY_LABELS[record.category]}
            </dd>
          </div>
          <div>
            <dt className="text-slate-400">Current Status</dt>
            <dd className="mt-1 font-medium text-slate-200">
              {STATUS_LABELS[record.status]}
            </dd>
          </div>
          <div>
            <dt className="text-slate-400">Created At</dt>
            <dd className="mt-1 font-medium text-slate-200">
              {formatDate(record.created_at)}
            </dd>
          </div>
          <div>
            <dt className="text-slate-400">Last Updated</dt>
            <dd className="mt-1 font-medium text-slate-200">
              {formatDate(record.updated_at)}
            </dd>
          </div>
        </dl>
      </div>

      <section
        aria-labelledby="ai-analysis-heading"
        className="rounded-xl border border-slate-800 bg-slate-900/70 p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <h2
              id="ai-analysis-heading"
              className="text-lg font-semibold text-white"
            >
              AI Analysis
            </h2>
            <span
              className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${AI_STATUS_STYLES[record.ai_analysis_status]}`}
            >
              {AI_ANALYSIS_STATUS_LABELS[record.ai_analysis_status]}
            </span>
          </div>

          {canAnalyzeRequest ? (
            <button
              type="button"
              onClick={() => void handleAnalyze()}
              disabled={analyzing}
              className="rounded-lg border border-sky-500/40 bg-sky-500/15 px-3.5 py-1.5 text-sm font-semibold text-sky-300 transition hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {analyzeButtonLabel}
            </button>
          ) : (
            <span className="text-xs text-slate-400">
              Read-only role (analysis disabled)
            </span>
          )}
        </div>

        <p className="mt-2 text-xs text-slate-400">
          AI recommendations are advisory only and do not automatically modify
          operational category, priority, or status.
        </p>

        {analysisError && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
          >
            <p className="font-medium">AI analysis failed</p>
            <p className="mt-1 text-rose-300">{analysisError}</p>
          </div>
        )}

        {hasSavedAnalysis ? (
          <div className="mt-4 space-y-4 border-t border-slate-800 pt-4">
            <div>
              <p className="text-xs font-medium text-slate-400">AI Summary</p>
              <p className="mt-1 text-sm text-slate-200">{record.ai_summary}</p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <p className="text-xs font-medium text-slate-400">
                  Suggested Category
                </p>
                <p className="mt-1 text-sm font-medium text-slate-200">
                  {record.ai_suggested_category
                    ? CATEGORY_LABELS[record.ai_suggested_category]
                    : '—'}
                </p>
              </div>
              <div>
                <p className="text-xs font-medium text-slate-400">
                  Suggested Priority
                </p>
                <div className="mt-1">
                  {record.ai_suggested_priority ? (
                    <PriorityBadge priority={record.ai_suggested_priority} />
                  ) : (
                    <span className="text-sm text-slate-400">—</span>
                  )}
                </div>
              </div>
            </div>

            <div>
              <p className="text-xs font-medium text-slate-400">
                Recommendation Rationale
              </p>
              <p className="mt-1 text-sm text-slate-300">
                {record.ai_rationale}
              </p>
            </div>

            {record.ai_analyzed_at && (
              <p className="text-xs text-slate-400">
                Last Successful Analysis: {formatDate(record.ai_analyzed_at)}
              </p>
            )}
          </div>
        ) : (
          !analysisError && (
            <p className="mt-4 border-t border-slate-800 pt-4 text-sm text-slate-400">
              {analyzing
                ? 'Analyzing request with AI...'
                : 'This request has not been analyzed yet. Select "Analyze with AI" to generate structured recommendations.'}
            </p>
          )
        )}
      </section>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <h2 className="text-lg font-semibold text-white">Update Request</h2>

        {isTerminal ? (
          <p className="mt-2 text-sm text-slate-400">
            This request is in terminal status{' '}
            <span className="font-semibold text-slate-200">
              {STATUS_LABELS[record.status]}
            </span>{' '}
            and cannot be modified further.
          </p>
        ) : !canUpdateRequest ? (
          <p className="mt-2 text-sm text-slate-400">
            Your workspace role is read-only and cannot modify this request.
          </p>
        ) : (
          <form onSubmit={handleUpdate} className="mt-4 space-y-4">
            {saveError && (
              <div
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
              >
                {saveError}
              </div>
            )}

            <div>
              <label
                htmlFor="detail-title"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Title
              </label>
              <input
                id="detail-title"
                type="text"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="detail-description"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Description
              </label>
              <textarea
                id="detail-description"
                rows={4}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <div>
                <label
                  htmlFor="detail-category"
                  className="mb-1 block text-xs font-medium text-slate-300"
                >
                  Category
                </label>
                <select
                  id="detail-category"
                  value={category}
                  onChange={(event) =>
                    setCategory(event.target.value as RequestCategory)
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
                >
                  {REQUEST_CATEGORIES.map((value) => (
                    <option key={value} value={value}>
                      {CATEGORY_LABELS[value]}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="detail-priority"
                  className="mb-1 block text-xs font-medium text-slate-300"
                >
                  Priority
                </label>
                <select
                  id="detail-priority"
                  value={priority}
                  onChange={(event) =>
                    setPriority(event.target.value as RequestPriority)
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
                >
                  {REQUEST_PRIORITIES.map((value) => (
                    <option key={value} value={value}>
                      {PRIORITY_LABELS[value]}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="detail-status"
                  className="mb-1 block text-xs font-medium text-slate-300"
                >
                  Lifecycle Status
                </label>
                <select
                  id="detail-status"
                  value={status}
                  onChange={(event) =>
                    setStatus(event.target.value as RequestStatus)
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
                >
                  {selectableStatuses.map((value) => (
                    <option key={value} value={value}>
                      {STATUS_LABELS[value]}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {saving ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        )}
      </div>

      <WorkflowPipeline
        workflowRun={latestWorkflowRun}
        approvals={approvals}
      />

      <WorkflowSection
        requestId={record.id}
        onWorkflowRunChange={setLatestWorkflowRun}
      />

      <ApprovalSection
        requestId={record.id}
        requestStatus={record.status}
        requestCreatedByUserId={record.created_by_user_id ?? null}
        latestWorkflowRun={latestWorkflowRun}
        onApprovalsChange={setApprovals}
      />

      <ExecutionSection
        requestId={record.id}
        requestStatus={record.status}
        approvals={approvals}
      />
    </section>
  )
}
