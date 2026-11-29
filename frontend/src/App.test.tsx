import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import * as knowledgeApi from './api/knowledge'
import * as requestsApi from './api/requests'

vi.mock('./api/requests', () => ({
  listRequests: vi.fn(),
  createRequest: vi.fn(),
  getRequest: vi.fn(),
  updateRequest: vi.fn(),
  analyzeRequest: vi.fn(),
}))

vi.mock('./api/knowledge', () => ({
  listKnowledgeDocuments: vi.fn(),
  getKnowledgeDocument: vi.fn(),
  uploadKnowledgeDocument: vi.fn(),
  deleteKnowledgeDocument: vi.fn(),
  searchKnowledge: vi.fn(),
}))

describe('App', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.replaceState({}, '', '/')
  })

  it('renders the OpsBridge AI home page and navigates with browser back/forward', async () => {
    vi.mocked(requestsApi.listRequests).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })

    render(<App />)

    expect(
      screen.getByRole('heading', { name: /opsbridge ai/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/human-in-the-loop operations copilot/i),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('link', { name: 'Requests' }))
    expect(window.location.pathname).toBe('/requests')
    expect(
      await screen.findByRole('heading', { name: /operational requests/i }),
    ).toBeInTheDocument()

    window.history.replaceState({}, '', '/')
    fireEvent(window, new PopStateEvent('popstate'))
    expect(
      await screen.findByRole('heading', { name: /opsbridge ai/i }),
    ).toBeInTheDocument()
  })

  it('navigates to the Knowledge Base route', async () => {
    vi.mocked(knowledgeApi.listKnowledgeDocuments).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 10,
      total_pages: 0,
    })

    render(<App />)
    fireEvent.click(screen.getByRole('link', { name: 'Knowledge Base' }))
    expect(window.location.pathname).toBe('/knowledge')
    expect(
      await screen.findByRole('heading', { name: /knowledge base/i }),
    ).toBeInTheDocument()
  })

  it('renders a 404 view for unknown routes', () => {
    window.history.replaceState({}, '', '/unknown/route')
    render(<App />)

    expect(
      screen.getByRole('heading', { name: /route not found/i }),
    ).toBeInTheDocument()
    expect(screen.getByText('/unknown/route')).toBeInTheDocument()
  })
})
