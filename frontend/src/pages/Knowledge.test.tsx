import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as knowledgeApi from '../api/knowledge'
import { KnowledgePage } from './KnowledgePage'
import type { KnowledgeDocument } from '../types/knowledge'

vi.mock('../api/knowledge', () => ({
  listKnowledgeDocuments: vi.fn(),
  getKnowledgeDocument: vi.fn(),
  uploadKnowledgeDocument: vi.fn(),
  deleteKnowledgeDocument: vi.fn(),
  searchKnowledge: vi.fn(),
}))

const COMPLETED_DOC: KnowledgeDocument = {
  id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
  filename: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.pdf',
  original_filename: 'employee_access_policy.pdf',
  file_type: 'pdf',
  file_size: 2048,
  content_hash: 'abc123',
  processing_status: 'completed',
  processing_error: null,
  chunk_count: 3,
  created_at: '2026-11-27T10:00:00Z',
  updated_at: '2026-11-27T10:00:00Z',
}

const FAILED_DOC: KnowledgeDocument = {
  id: 'ffffffff-1111-2222-3333-444444444444',
  filename: 'ffffffff-1111-2222-3333-444444444444.pdf',
  original_filename: 'corrupt_handbook.pdf',
  file_type: 'pdf',
  file_size: 512,
  content_hash: 'def456',
  processing_status: 'failed',
  processing_error: 'Unable to parse PDF document.',
  chunk_count: 0,
  created_at: '2026-11-27T09:00:00Z',
  updated_at: '2026-11-27T09:00:00Z',
}

describe('KnowledgePage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders loading state and then empty state when no documents exist', async () => {
    let resolveList!: (value: {
      items: KnowledgeDocument[]
      total: number
      page: number
      page_size: number
      total_pages: number
    }) => void
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveList = resolve
        }),
    )

    render(<KnowledgePage />)
    expect(screen.getByRole('status')).toHaveTextContent(/loading documents/i)

    resolveList({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })

    expect(
      await screen.findByText(/no knowledge documents uploaded yet/i),
    ).toBeInTheDocument()
  })

  it('renders document list error state', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockRejectedValue(
      new Error('Database unreachable'),
    )

    render(<KnowledgePage />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/unable to load documents/i)
    expect(alert).toHaveTextContent(/database unreachable/i)
  })

  it('renders document list with processing statuses and inspects details', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockResolvedValue({
      items: [COMPLETED_DOC, FAILED_DOC],
      total: 2,
      page: 1,
      page_size: 10,
      total_pages: 1,
    })
    vi.mocked(knowledgeApi.getKnowledgeDocument).mockResolvedValue(FAILED_DOC)

    render(<KnowledgePage />)

    const table = await screen.findByRole('table')
    expect(
      within(table).getByText('employee_access_policy.pdf'),
    ).toBeInTheDocument()
    expect(within(table).getByText('Completed')).toBeInTheDocument()
    expect(within(table).getByText('corrupt_handbook.pdf')).toBeInTheDocument()
    expect(within(table).getByText('Failed')).toBeInTheDocument()

    const failedRow = within(table)
      .getByText('corrupt_handbook.pdf')
      .closest('tr')!
    fireEvent.click(within(failedRow).getByRole('button', { name: 'Details' }))

    const detailRegion = await screen.findByLabelText(
      /selected document details/i,
    )
    expect(
      within(detailRegion).getByText(/unable to parse pdf document/i),
    ).toBeInTheDocument()
  })

  it('validates upload input and handles successful document upload', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })
    vi.mocked(knowledgeApi.uploadKnowledgeDocument).mockResolvedValue(
      COMPLETED_DOC,
    )

    render(<KnowledgePage />)
    await screen.findByText(/no knowledge documents uploaded yet/i)

    // Missing file validation
    fireEvent.click(screen.getByRole('button', { name: /upload document/i }))
    expect(
      await screen.findByText(/please select a pdf, docx, or txt file/i),
    ).toBeInTheDocument()
    expect(knowledgeApi.uploadKnowledgeDocument).not.toHaveBeenCalled()

    // Unsupported extension validation
    const input = screen.getByLabelText(/select knowledge document/i)
    const badFile = new File(['hello'], 'malware.exe', {
      type: 'application/octet-stream',
    })
    fireEvent.change(input, { target: { files: [badFile] } })
    fireEvent.click(screen.getByRole('button', { name: /upload document/i }))
    expect(
      await screen.findByText(/unsupported file type/i),
    ).toBeInTheDocument()

    // Valid file upload
    const pdfFile = new File(['%PDF-1.4 content'], 'employee_access_policy.pdf', {
      type: 'application/pdf',
    })
    fireEvent.change(input, { target: { files: [pdfFile] } })
    fireEvent.click(screen.getByRole('button', { name: /upload document/i }))

    expect(
      await screen.findByText(/uploaded "employee_access_policy.pdf" \(3 chunks indexed\)/i),
    ).toBeInTheDocument()
    expect(knowledgeApi.uploadKnowledgeDocument).toHaveBeenCalledWith(pdfFile)
  })

  it('requires confirmation before deleting a document', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockResolvedValue({
      items: [COMPLETED_DOC],
      total: 1,
      page: 1,
      page_size: 10,
      total_pages: 1,
    })
    vi.mocked(knowledgeApi.deleteKnowledgeDocument).mockResolvedValue(undefined)

    render(<KnowledgePage />)
    const table = await screen.findByRole('table')

    fireEvent.click(within(table).getByRole('button', { name: 'Delete' }))
    expect(knowledgeApi.deleteKnowledgeDocument).not.toHaveBeenCalled()

    fireEvent.click(
      within(table).getByRole('button', { name: 'Confirm Delete' }),
    )
    await waitFor(() => {
      expect(knowledgeApi.deleteKnowledgeDocument).toHaveBeenCalledWith(
        COMPLETED_DOC.id,
      )
    })
  })

  it('executes semantic search, renders source attribution, and handles search errors', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockResolvedValue({
      items: [COMPLETED_DOC],
      total: 1,
      page: 1,
      page_size: 10,
      total_pages: 1,
    })
    vi.mocked(knowledgeApi.searchKnowledge)
      .mockResolvedValueOnce({
        query: 'access policy',
        top_k: 5,
        min_similarity: 0.0,
        results: [
          {
            document_id: COMPLETED_DOC.id,
            filename: 'employee_access_policy.pdf',
            chunk_id: 'chunk-1',
            chunk_index: 2,
            content:
              'Access requests must be approved by the department manager.',
            page_number: 4,
            similarity: 0.8912,
          },
        ],
      })
      .mockRejectedValueOnce(new Error('Embedding provider unavailable'))

    render(<KnowledgePage />)
    await screen.findByRole('table')

    const searchSection = screen.getByRole('region', {
      name: /semantic search/i,
    })
    fireEvent.change(
      within(searchSection).getByLabelText(/search query/i),
      { target: { value: 'access policy' } },
    )
    fireEvent.click(
      within(searchSection).getByRole('button', { name: 'Search' }),
    )

    const resultCard = (
      await within(searchSection).findByText(
        'Access requests must be approved by the department manager.',
      )
    ).closest('article')!
    expect(
      within(resultCard).getByText('employee_access_policy.pdf'),
    ).toBeInTheDocument()
    expect(within(resultCard).getByText('Page 4')).toBeInTheDocument()
    expect(within(resultCard).getByText('Chunk #2')).toBeInTheDocument()
    expect(
      within(resultCard).getByText(/cosine similarity: 0\.8912/i),
    ).toBeInTheDocument()

    // Error state on second search
    fireEvent.click(
      within(searchSection).getByRole('button', { name: 'Search' }),
    )
    const alert = await within(searchSection).findByRole('alert')
    expect(alert).toHaveTextContent(/embedding provider unavailable/i)
  })
})
