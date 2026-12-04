import { useEffect, useState } from 'react'
import { listRequests } from '../api/requests'
import { useOptionalAuth } from '../auth/AuthContext'
import { PriorityBadge, StatusBadge } from '../components/StatusBadge'
import {
  CATEGORY_LABELS,
  PRIORITY_LABELS,
  REQUEST_CATEGORIES,
  REQUEST_PRIORITIES,
  REQUEST_STATUSES,
  STATUS_LABELS,
  type OperationalRequest,
  type RequestCategory,
  type RequestPriority,
  type RequestStatus,
} from '../types/request'

interface RequestsPageProps {
  onNavigate: (path: string) => void
}

const PAGE_SIZE = 10

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString()
}

export function RequestsPage({ onNavigate }: RequestsPageProps) {
  const { hasPermission } = useOptionalAuth()
  const canCreateRequest = hasPermission('request:create')
  const [items, setItems] = useState<OperationalRequest[]>([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [page, setPage] = useState(1)
  const [searchInput, setSearchInput] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<RequestStatus | ''>('')
  const [categoryFilter, setCategoryFilter] = useState<RequestCategory | ''>('')
  const [priorityFilter, setPriorityFilter] = useState<RequestPriority | ''>('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadTick, setReloadTick] = useState(0)

  useEffect(() => {
    let active = true
    listRequests({
      page,
      page_size: PAGE_SIZE,
      status: statusFilter,
      category: categoryFilter,
      priority: priorityFilter,
      search: searchQuery,
    })
      .then((response) => {
        if (!active) return
        setItems(response.items)
        setTotal(response.total)
        setTotalPages(response.total_pages)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(
          err instanceof Error ? err.message : 'Failed to load requests.',
        )
        setLoading(false)
      })

    return () => {
      active = false
    }
  }, [page, statusFilter, categoryFilter, priorityFilter, searchQuery, reloadTick])

  const triggerReload = () => {
    setLoading(true)
    setError(null)
    setReloadTick((prev) => prev + 1)
  }

  const handleSearchSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    setLoading(true)
    setError(null)
    setPage(1)
    setSearchQuery(searchInput.trim())
  }

  const handleClearFilters = () => {
    setLoading(true)
    setError(null)
    setSearchInput('')
    setSearchQuery('')
    setStatusFilter('')
    setCategoryFilter('')
    setPriorityFilter('')
    setPage(1)
  }

  const hasActiveFilters = Boolean(
    searchQuery || statusFilter || categoryFilter || priorityFilter,
  )

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Operational Requests</h1>
          <p className="mt-1 text-sm text-slate-400">
            Browse, filter, and inspect submitted requests.
          </p>
        </div>
        {canCreateRequest ? (
          <button
            type="button"
            onClick={() => onNavigate('/requests/new')}
            className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400"
          >
            New Request
          </button>
        ) : null}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <form
          onSubmit={handleSearchSubmit}
          className="grid gap-3 md:grid-cols-5"
        >
          <div className="md:col-span-2">
            <label
              htmlFor="requests-search"
              className="mb-1 block text-xs font-medium text-slate-400"
            >
              Search title or description
            </label>
            <div className="flex gap-2">
              <input
                id="requests-search"
                type="search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder="Search requests..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
              />
              <button
                type="submit"
                className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700"
              >
                Search
              </button>
            </div>
          </div>

          <div>
            <label
              htmlFor="status-filter"
              className="mb-1 block text-xs font-medium text-slate-400"
            >
              Status
            </label>
            <select
              id="status-filter"
              value={statusFilter}
              onChange={(event) => {
                setLoading(true)
                setError(null)
                setStatusFilter(event.target.value as RequestStatus | '')
                setPage(1)
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
            >
              <option value="">All statuses</option>
              {REQUEST_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {STATUS_LABELS[value]}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="category-filter"
              className="mb-1 block text-xs font-medium text-slate-400"
            >
              Category
            </label>
            <select
              id="category-filter"
              value={categoryFilter}
              onChange={(event) => {
                setLoading(true)
                setError(null)
                setCategoryFilter(event.target.value as RequestCategory | '')
                setPage(1)
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
            >
              <option value="">All categories</option>
              {REQUEST_CATEGORIES.map((value) => (
                <option key={value} value={value}>
                  {CATEGORY_LABELS[value]}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="priority-filter"
              className="mb-1 block text-xs font-medium text-slate-400"
            >
              Priority
            </label>
            <select
              id="priority-filter"
              value={priorityFilter}
              onChange={(event) => {
                setLoading(true)
                setError(null)
                setPriorityFilter(event.target.value as RequestPriority | '')
                setPage(1)
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
            >
              <option value="">All priorities</option>
              {REQUEST_PRIORITIES.map((value) => (
                <option key={value} value={value}>
                  {PRIORITY_LABELS[value]}
                </option>
              ))}
            </select>
          </div>
        </form>

        {hasActiveFilters && (
          <div className="mt-3 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
            <span>Showing filtered results ({total} total)</span>
            <button
              type="button"
              onClick={handleClearFilters}
              className="font-medium text-sky-400 hover:text-sky-300"
            >
              Clear filters
            </button>
          </div>
        )}
      </div>

      {loading ? (
        <div
          role="status"
          className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-300"
        >
          Loading requests...
        </div>
      ) : error ? (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/40 p-6 text-sm text-rose-200"
        >
          <p className="font-semibold">Unable to load requests</p>
          <p className="mt-1 text-rose-300">{error}</p>
          <button
            type="button"
            onClick={triggerReload}
            className="mt-4 rounded-lg border border-rose-400/40 px-3 py-1.5 text-xs font-semibold text-rose-100 hover:bg-rose-900/40"
          >
            Retry
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center">
          <p className="text-base font-medium text-slate-200">
            No requests found
          </p>
          <p className="mt-1 text-sm text-slate-400">
            {hasActiveFilters
              ? 'Try adjusting or clearing your search and filters.'
              : 'Submit the first operational request to get started.'}
          </p>
          <div className="mt-4">
            <button
              type="button"
              onClick={() => onNavigate('/requests/new')}
              className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400"
            >
              Create Request
            </button>
          </div>
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-slate-800 bg-slate-900 text-xs uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-3">ID</th>
                  <th className="px-4 py-3">Title</th>
                  <th className="px-4 py-3">Category</th>
                  <th className="px-4 py-3">Priority</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {items.map((item) => (
                  <tr
                    key={item.id}
                    className="transition hover:bg-slate-800/40"
                  >
                    <td className="px-4 py-3 font-mono text-xs text-slate-400">
                      {item.id.slice(0, 8)}
                    </td>
                    <td className="px-4 py-3 font-medium text-white">
                      <a
                        href={`/requests/${item.id}`}
                        onClick={(event) => {
                          event.preventDefault()
                          onNavigate(`/requests/${item.id}`)
                        }}
                        className="hover:text-sky-300 hover:underline"
                      >
                        {item.title}
                      </a>
                    </td>
                    <td className="px-4 py-3 text-slate-300">
                      {CATEGORY_LABELS[item.category]}
                    </td>
                    <td className="px-4 py-3">
                      <PriorityBadge priority={item.priority} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={item.status} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-400">
                      {formatDate(item.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between border-t border-slate-800 px-4 py-3 text-xs text-slate-400">
            <span>
              Page {page} of {Math.max(totalPages, 1)} ({total} total)
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => {
                  setLoading(true)
                  setError(null)
                  setPage((prev) => Math.max(1, prev - 1))
                }}
                className="rounded-lg border border-slate-700 px-3 py-1.5 font-medium text-slate-200 disabled:cursor-not-allowed disabled:opacity-40 hover:enabled:bg-slate-800"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => {
                  setLoading(true)
                  setError(null)
                  setPage((prev) => prev + 1)
                }}
                className="rounded-lg border border-slate-700 px-3 py-1.5 font-medium text-slate-200 disabled:cursor-not-allowed disabled:opacity-40 hover:enabled:bg-slate-800"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  )
}
