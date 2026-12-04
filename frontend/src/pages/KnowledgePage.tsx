import { useEffect, useState } from 'react'
import { useOptionalAuth } from '../auth/AuthContext'
import {
  deleteKnowledgeDocument,
  getKnowledgeDocument,
  listKnowledgeDocuments,
  searchKnowledge,
  uploadKnowledgeDocument,
} from '../api/knowledge'
import {
  KNOWLEDGE_STATUS_LABELS,
  type KnowledgeDocument,
  type KnowledgeProcessingStatus,
  type KnowledgeSearchResult,
} from '../types/knowledge'

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024
const SUPPORTED_EXTENSIONS = new Set(['pdf', 'docx', 'txt'])
const PAGE_SIZE = 10

const STATUS_STYLES: Record<KnowledgeProcessingStatus, string> = {
  uploaded: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
  processing: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  completed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  failed: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString()
}

export function KnowledgePage() {
  const { activeWorkspace, hasPermission } = useOptionalAuth()
  const canUpload = hasPermission('knowledge:upload')
  const canDelete = hasPermission('knowledge:delete')
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState<
    KnowledgeProcessingStatus | ''
  >('')
  const [docsLoading, setDocsLoading] = useState(true)
  const [docsError, setDocsError] = useState<string | null>(null)
  const [reloadTick, setReloadTick] = useState(0)

  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [fileInputKey, setFileInputKey] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null)

  const [selectedDoc, setSelectedDoc] = useState<KnowledgeDocument | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const [searchQuery, setSearchQuery] = useState('')
  const [topK, setTopK] = useState(5)
  const [searchDocId, setSearchDocId] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [hasSearched, setHasSearched] = useState(false)
  const [searchResults, setSearchResults] = useState<KnowledgeSearchResult[]>(
    [],
  )

  useEffect(() => {
    let active = true
    listKnowledgeDocuments({
      page,
      page_size: PAGE_SIZE,
      status: statusFilter,
    })
      .then((response) => {
        if (!active) return
        setDocuments(response.items)
        setTotal(response.total)
        setTotalPages(response.total_pages)
        setDocsError(null)
        setDocsLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setDocsError(
          err instanceof Error ? err.message : 'Failed to load documents.',
        )
        setDocsLoading(false)
      })

    return () => {
      active = false
    }
  }, [page, statusFilter, reloadTick])

  const refreshDocuments = () => {
    setDocsLoading(true)
    setDocsError(null)
    setReloadTick((prev) => prev + 1)
  }

  const handleUpload = async (event: React.FormEvent) => {
    event.preventDefault()
    setUploadError(null)
    setUploadSuccess(null)

    if (!selectedFile) {
      setUploadError('Please select a PDF, DOCX, or TXT file to upload.')
      return
    }

    const ext = selectedFile.name.split('.').pop()?.toLowerCase() ?? ''
    if (!SUPPORTED_EXTENSIONS.has(ext)) {
      setUploadError('Unsupported file type. Allowed types: PDF, DOCX, TXT.')
      return
    }
    if (selectedFile.size === 0) {
      setUploadError('Uploaded file is empty.')
      return
    }
    if (selectedFile.size > MAX_UPLOAD_BYTES) {
      setUploadError('File exceeds the 10 MB maximum upload size.')
      return
    }

    setUploading(true)
    try {
      const created = await uploadKnowledgeDocument(selectedFile)
      setUploadSuccess(
        `Uploaded "${created.original_filename}" (${created.chunk_count} chunks indexed).`,
      )
      setSelectedFile(null)
      setFileInputKey((prev) => prev + 1)
      setSelectedDoc(created)
      setPage(1)
      refreshDocuments()
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : 'Failed to upload document.',
      )
      refreshDocuments()
    } finally {
      setUploading(false)
    }
  }

  const handleInspectDocument = async (documentId: string) => {
    setDetailLoading(true)
    setDetailError(null)
    try {
      const doc = await getKnowledgeDocument(documentId)
      setSelectedDoc(doc)
    } catch (err) {
      setDetailError(
        err instanceof Error ? err.message : 'Failed to load document details.',
      )
    } finally {
      setDetailLoading(false)
    }
  }

  const handleConfirmDelete = async (documentId: string) => {
    setDeletingId(documentId)
    setDeleteError(null)
    try {
      await deleteKnowledgeDocument(documentId)
      setConfirmDeleteId(null)
      if (selectedDoc?.id === documentId) {
        setSelectedDoc(null)
      }
      refreshDocuments()
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : 'Failed to delete document.',
      )
    } finally {
      setDeletingId(null)
    }
  }

  const handleSearch = async (event: React.FormEvent) => {
    event.preventDefault()
    setSearchError(null)

    const trimmed = searchQuery.trim()
    if (!trimmed) {
      setSearchError('Enter a search query.')
      return
    }

    setSearching(true)
    try {
      const response = await searchKnowledge({
        query: trimmed,
        top_k: topK,
        document_ids: searchDocId ? [searchDocId] : undefined,
      })
      setSearchResults(response.results)
      setHasSearched(true)
    } catch (err) {
      setSearchError(
        err instanceof Error ? err.message : 'Knowledge search failed.',
      )
    } finally {
      setSearching(false)
    }
  }

  const completedDocs = documents.filter(
    (doc) => doc.processing_status === 'completed',
  )

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Knowledge Base</h1>
          <p className="mt-1 text-sm text-slate-400">
            Upload company documents (PDF, DOCX, TXT) and run semantic search
            with source attribution.
          </p>
        </div>
        {activeWorkspace ? (
          <p className="rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-1.5 text-xs text-sky-200">
            Workspace-isolated index: {activeWorkspace.workspace_name}
          </p>
        ) : null}
      </div>

      {canUpload ? (
        <section
          aria-labelledby="upload-heading"
          className="rounded-xl border border-slate-800 bg-slate-900/70 p-6"
        >
          <h2 id="upload-heading" className="text-lg font-semibold text-white">
            Upload Document
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Supported formats: PDF, DOCX, TXT. Maximum size: 10 MB.
          </p>

          <form onSubmit={handleUpload} className="mt-4 space-y-4">
            <div className="flex flex-wrap items-center gap-3">
              <label htmlFor="knowledge-file-input" className="sr-only">
                Select knowledge document
              </label>
              <input
                key={fileInputKey}
                id="knowledge-file-input"
                type="file"
                accept=".pdf,.docx,.txt"
                onChange={(event) => {
                  setUploadError(null)
                  setUploadSuccess(null)
                  setSelectedFile(event.target.files?.[0] ?? null)
                }}
                className="block w-full max-w-md text-sm text-slate-300 file:mr-3 file:rounded-lg file:border file:border-slate-700 file:bg-slate-800 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-slate-100 hover:file:bg-slate-700"
              />
              <button
                type="submit"
                disabled={uploading}
                className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {uploading ? 'Uploading & Indexing...' : 'Upload Document'}
              </button>
            </div>

            {uploadError && (
              <div
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
              >
                {uploadError}
              </div>
            )}

            {uploadSuccess && (
              <div
                role="status"
                className="rounded-lg border border-emerald-500/40 bg-emerald-950/40 p-3 text-sm text-emerald-200"
              >
                {uploadSuccess}
              </div>
            )}
          </form>
        </section>
      ) : null}

      <section
        aria-labelledby="documents-heading"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2
            id="documents-heading"
            className="text-lg font-semibold text-white"
          >
            Uploaded Documents
          </h2>
          <div>
            <label htmlFor="doc-status-filter" className="sr-only">
              Filter by status
            </label>
            <select
              id="doc-status-filter"
              value={statusFilter}
              onChange={(event) => {
                setDocsLoading(true)
                setDocsError(null)
                setStatusFilter(
                  event.target.value as KnowledgeProcessingStatus | '',
                )
                setPage(1)
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white focus:border-sky-500 focus:outline-none"
            >
              <option value="">All statuses</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
              <option value="processing">Processing</option>
              <option value="uploaded">Uploaded</option>
            </select>
          </div>
        </div>

        {deleteError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
          >
            {deleteError}
          </div>
        )}

        {docsLoading ? (
          <div
            role="status"
            className="rounded-lg border border-slate-800 bg-slate-950/50 p-6 text-center text-sm text-slate-300"
          >
            Loading documents...
          </div>
        ) : docsError ? (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-4 text-sm text-rose-200"
          >
            <p className="font-semibold">Unable to load documents</p>
            <p className="mt-1 text-rose-300">{docsError}</p>
            <button
              type="button"
              onClick={refreshDocuments}
              className="mt-3 rounded-lg border border-rose-400/40 px-3 py-1 text-xs font-semibold text-rose-100 hover:bg-rose-900/40"
            >
              Retry
            </button>
          </div>
        ) : documents.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-8 text-center text-sm text-slate-400">
            No knowledge documents uploaded yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-3 py-2.5">Filename</th>
                  <th className="px-3 py-2.5">Type</th>
                  <th className="px-3 py-2.5">Size</th>
                  <th className="px-3 py-2.5">Chunks</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5">Uploaded</th>
                  <th className="px-3 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {documents.map((doc) => (
                  <tr key={doc.id} className="hover:bg-slate-800/30">
                    <td className="px-3 py-2.5 font-medium text-white">
                      <button
                        type="button"
                        onClick={() => void handleInspectDocument(doc.id)}
                        className="text-left hover:text-sky-300 hover:underline"
                      >
                        {doc.original_filename}
                      </button>
                    </td>
                    <td className="px-3 py-2.5 uppercase text-slate-300">
                      {doc.file_type}
                    </td>
                    <td className="px-3 py-2.5 text-slate-300">
                      {formatBytes(doc.file_size)}
                    </td>
                    <td className="px-3 py-2.5 text-slate-300">
                      {doc.chunk_count}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${STATUS_STYLES[doc.processing_status]}`}
                      >
                        {KNOWLEDGE_STATUS_LABELS[doc.processing_status]}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-xs text-slate-400">
                      {formatDate(doc.created_at)}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      {confirmDeleteId === doc.id ? (
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            disabled={deletingId === doc.id}
                            onClick={() => void handleConfirmDelete(doc.id)}
                            className="rounded bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
                          >
                            {deletingId === doc.id
                              ? 'Deleting...'
                              : 'Confirm Delete'}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleInspectDocument(doc.id)}
                            className="rounded border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                          >
                            Details
                          </button>
                          {canDelete ? (
                            <button
                              type="button"
                              onClick={() => {
                                setDeleteError(null)
                                setConfirmDeleteId(doc.id)
                              }}
                              className="rounded border border-rose-500/40 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-950/50"
                            >
                              Delete
                            </button>
                          ) : null}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
              <span>
                Page {page} of {Math.max(totalPages, 1)} ({total} total)
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => {
                    setDocsLoading(true)
                    setPage((prev) => Math.max(1, prev - 1))
                  }}
                  className="rounded-lg border border-slate-700 px-3 py-1 font-medium text-slate-200 disabled:opacity-40 hover:enabled:bg-slate-800"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => {
                    setDocsLoading(true)
                    setPage((prev) => prev + 1)
                  }}
                  className="rounded-lg border border-slate-700 px-3 py-1 font-medium text-slate-200 disabled:opacity-40 hover:enabled:bg-slate-800"
                >
                  Next
                </button>
              </div>
            </div>
          </div>
        )}

        {detailLoading && (
          <p className="text-xs text-slate-400">Loading document details...</p>
        )}
        {detailError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
          >
            {detailError}
          </div>
        )}
        {selectedDoc && (
          <div
            aria-label="Selected document details"
            className="rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-xs"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                Document Details: {selectedDoc.original_filename}
              </h3>
              <button
                type="button"
                onClick={() => setSelectedDoc(null)}
                className="text-slate-400 hover:text-white"
              >
                Close
              </button>
            </div>
            <dl className="mt-3 grid gap-3 sm:grid-cols-2">
              <div>
                <dt className="text-slate-400">Document ID</dt>
                <dd className="mt-0.5 font-mono text-slate-200">
                  {selectedDoc.id}
                </dd>
              </div>
              <div>
                <dt className="text-slate-400">Content Hash (SHA-256)</dt>
                <dd className="mt-0.5 truncate font-mono text-slate-200">
                  {selectedDoc.content_hash}
                </dd>
              </div>
              <div>
                <dt className="text-slate-400">Processing Status</dt>
                <dd className="mt-0.5 text-slate-200">
                  {KNOWLEDGE_STATUS_LABELS[selectedDoc.processing_status]}
                </dd>
              </div>
              <div>
                <dt className="text-slate-400">Chunks Indexed</dt>
                <dd className="mt-0.5 text-slate-200">
                  {selectedDoc.chunk_count}
                </dd>
              </div>
              {selectedDoc.processing_error && (
                <div className="sm:col-span-2">
                  <dt className="text-rose-300">Processing Error</dt>
                  <dd className="mt-0.5 text-rose-200">
                    {selectedDoc.processing_error}
                  </dd>
                </div>
              )}
            </dl>
          </div>
        )}
      </section>

      <section
        aria-labelledby="search-heading"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-6"
      >
        <div>
          <h2 id="search-heading" className="text-lg font-semibold text-white">
            Semantic Search
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Retrieves actual stored document excerpts ranked by embedding cosine
            similarity (vector proximity, not factual certainty).
          </p>
        </div>

        <form onSubmit={handleSearch} className="grid gap-3 md:grid-cols-6">
          <div className="md:col-span-3">
            <label
              htmlFor="knowledge-search-query"
              className="mb-1 block text-xs font-medium text-slate-400"
            >
              Search Query
            </label>
            <input
              id="knowledge-search-query"
              type="text"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="e.g., What is our employee access request policy?"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
          </div>

          <div className="md:col-span-2">
            <label
              htmlFor="knowledge-search-doc"
              className="mb-1 block text-xs font-medium text-slate-400"
            >
              Filter by Document
            </label>
            <select
              id="knowledge-search-doc"
              value={searchDocId}
              onChange={(event) => setSearchDocId(event.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
            >
              <option value="">All completed documents</option>
              {completedDocs.map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.original_filename}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-end gap-2">
            <div className="w-20">
              <label
                htmlFor="knowledge-search-topk"
                className="mb-1 block text-xs font-medium text-slate-400"
              >
                Top K
              </label>
              <select
                id="knowledge-search-topk"
                value={topK}
                onChange={(event) => setTopK(Number(event.target.value))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-sm text-white focus:border-sky-500 focus:outline-none"
              >
                <option value={3}>3</option>
                <option value={5}>5</option>
                <option value={10}>10</option>
              </select>
            </div>
            <button
              type="submit"
              disabled={searching}
              className="flex-1 rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:opacity-50"
            >
              {searching ? 'Searching...' : 'Search'}
            </button>
          </div>
        </form>

        {searchError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
          >
            {searchError}
          </div>
        )}

        {searching && (
          <div
            role="status"
            className="rounded-lg border border-slate-800 bg-slate-950/50 p-6 text-center text-sm text-slate-300"
          >
            Searching knowledge base...
          </div>
        )}

        {!searching && hasSearched && searchResults.length === 0 && !searchError && (
          <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-6 text-center text-sm text-slate-400">
            No matching knowledge chunks found.
          </div>
        )}

        {!searching && searchResults.length > 0 && (
          <div className="space-y-3">
            {searchResults.map((result) => (
              <article
                key={result.chunk_id}
                className="rounded-lg border border-slate-800 bg-slate-950/60 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-sky-300">
                      {result.filename}
                    </span>
                    {result.page_number !== null && (
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-300">
                        Page {result.page_number}
                      </span>
                    )}
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-400">
                      Chunk #{result.chunk_index}
                    </span>
                  </div>
                  <span className="font-mono text-emerald-300">
                    Cosine Similarity: {result.similarity.toFixed(4)}
                  </span>
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
                  {result.content}
                </p>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
