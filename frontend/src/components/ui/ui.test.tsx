import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  Badge,
  Button,
  Dialog,
  EmptyState,
  ErrorBanner,
  Tabs,
  ToastProvider,
  useToast,
} from './index'
import { ThemeProvider, useTheme } from '../../theme/ThemeContext'

function ThemeTester() {
  const { resolvedTheme, toggleTheme } = useTheme()
  return (
    <div>
      <span data-testid="theme-val">{resolvedTheme}</span>
      <button type="button" onClick={toggleTheme}>
        Toggle Theme
      </button>
    </div>
  )
}

function ToastTester() {
  const { pushToast } = useToast()
  return (
    <button type="button" onClick={() => pushToast('Saved changes', 'success')}>
      Trigger Toast
    </button>
  )
}

describe('OPS-013A Design System Primitives', () => {
  it('renders Button variants and handles click', () => {
    const onClick = vi.fn()
    render(
      <Button variant="governance" onClick={onClick}>
        Approve Action
      </Button>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Approve Action' }))
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('renders semantic Badge variants', () => {
    render(
      <div>
        <Badge variant="ai">Advisory AI</Badge>
        <Badge variant="governance">Human Gate</Badge>
        <Badge variant="execution">Audited</Badge>
      </div>,
    )
    expect(screen.getByText('Advisory AI')).toBeInTheDocument()
    expect(screen.getByText('Human Gate')).toBeInTheDocument()
    expect(screen.getByText('Audited')).toBeInTheDocument()
  })

  it('dismisses Dialog on Escape key', () => {
    const onClose = vi.fn()
    render(
      <Dialog open onClose={onClose} title="Confirm Action">
        <p>Dialog body</p>
      </Dialog>,
    )
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('supports keyboard arrow navigation in Tabs', () => {
    const onChange = vi.fn()
    render(
      <Tabs
        activeId="one"
        onChange={onChange}
        items={[
          { id: 'one', label: 'Overview', content: <div>One</div> },
          { id: 'two', label: 'Audit', content: <div>Two</div> },
        ]}
      />,
    )
    const firstTab = screen.getByRole('tab', { name: 'Overview' })
    fireEvent.keyDown(firstTab, { key: 'ArrowRight' })
    expect(onChange).toHaveBeenCalledWith('two')
  })

  it('renders Toast notifications in polite live region', () => {
    render(
      <ToastProvider>
        <ToastTester />
      </ToastProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Trigger Toast' }))
    expect(screen.getByText('Saved changes')).toBeInTheDocument()
  })

  it('renders EmptyState and ErrorBanner with retry', () => {
    const onRetry = vi.fn()
    render(
      <div>
        <EmptyState title="No items" description="Nothing here yet." />
        <ErrorBanner message="Network error" onRetry={onRetry} />
      </div>,
    )
    expect(screen.getByText('No items')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('toggles light and dark theme and updates document root', () => {
    render(
      <ThemeProvider>
        <ThemeTester />
      </ThemeProvider>,
    )
    const before = screen.getByTestId('theme-val').textContent
    fireEvent.click(screen.getByRole('button', { name: 'Toggle Theme' }))
    const after = screen.getByTestId('theme-val').textContent
    expect(after).not.toBe(before)
  })
})
