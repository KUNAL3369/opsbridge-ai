import { useState } from 'react'
import { createRequest } from '../api/requests'
import { useOptionalAuth } from '../auth/AuthContext'
import {
  CATEGORY_LABELS,
  PRIORITY_LABELS,
  REQUEST_CATEGORIES,
  REQUEST_PRIORITIES,
  type RequestCategory,
  type RequestPriority,
} from '../types/request'

interface CreateRequestPageProps {
  onNavigate: (path: string, notice?: string) => void
}

interface FormErrors {
  title?: string
  description?: string
}

export function CreateRequestPage({ onNavigate }: CreateRequestPageProps) {
  const { hasPermission } = useOptionalAuth()
  const canCreateRequest = hasPermission('request:create')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState<RequestCategory>('access_request')
  const [priority, setPriority] = useState<RequestPriority>('medium')
  const [fieldErrors, setFieldErrors] = useState<FormErrors>({})
  const [apiError, setApiError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  if (!canCreateRequest) {
    return (
      <section className="mx-auto max-w-xl rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <h1 className="text-xl font-bold text-white">Read-Only Role</h1>
        <p className="mt-2 text-sm text-slate-300">
          Your role in this workspace does not permit creating new operational
          requests.
        </p>
        <button
          type="button"
          onClick={() => onNavigate('/requests')}
          className="mt-4 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
        >
          Back to Requests
        </button>
      </section>
    )
  }

  const validate = (): FormErrors => {
    const errors: FormErrors = {}
    if (!title.trim()) {
      errors.title = 'Title is required.'
    } else if (title.trim().length > 200) {
      errors.title = 'Title must be 200 characters or fewer.'
    }

    if (!description.trim()) {
      errors.description = 'Description is required.'
    }
    return errors
  }

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setApiError(null)

    const errors = validate()
    setFieldErrors(errors)
    if (Object.keys(errors).length > 0) {
      return
    }

    setSubmitting(true)
    try {
      const created = await createRequest({
        title: title.trim(),
        description: description.trim(),
        category,
        priority,
      })
      onNavigate(
        `/requests/${created.id}`,
        'Request submitted successfully.',
      )
    } catch (err) {
      setApiError(
        err instanceof Error ? err.message : 'Failed to submit request.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Create Operational Request</h1>
        <p className="mt-1 text-sm text-slate-400">
          Submit a new IT or operations request for tracking.
        </p>
      </div>

      {apiError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/40 p-4 text-sm text-rose-200"
        >
          {apiError}
        </div>
      )}

      <form
        noValidate
        onSubmit={handleSubmit}
        className="space-y-5 rounded-xl border border-slate-800 bg-slate-900/70 p-6"
      >
        <div>
          <label
            htmlFor="request-title"
            className="mb-1.5 block text-sm font-medium text-slate-200"
          >
            Title
          </label>
          <input
            id="request-title"
            type="text"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="e.g., Request access to analytics workspace"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
          {fieldErrors.title && (
            <p className="mt-1 text-xs text-rose-400">{fieldErrors.title}</p>
          )}
        </div>

        <div>
          <label
            htmlFor="request-description"
            className="mb-1.5 block text-sm font-medium text-slate-200"
          >
            Description
          </label>
          <textarea
            id="request-description"
            rows={5}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Describe the issue or access needed..."
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
          {fieldErrors.description && (
            <p className="mt-1 text-xs text-rose-400">
              {fieldErrors.description}
            </p>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="request-category"
              className="mb-1.5 block text-sm font-medium text-slate-200"
            >
              Category
            </label>
            <select
              id="request-category"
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
              htmlFor="request-priority"
              className="mb-1.5 block text-sm font-medium text-slate-200"
            >
              Priority
            </label>
            <select
              id="request-priority"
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
        </div>

        <div className="flex items-center justify-end gap-3 pt-2">
          <button
            type="button"
            onClick={() => onNavigate('/requests')}
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm font-medium text-slate-300 hover:bg-slate-800"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting ? 'Submitting...' : 'Submit Request'}
          </button>
        </div>
      </form>
    </section>
  )
}
