import { useEffect, useState } from 'react'
import { listTools } from '../api/executions'
import type { ToolMetadata } from '../types/execution'
import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ErrorBanner,
  Skeleton,
} from '../components/ui'

export function IntegrationsPage() {
  const [tools, setTools] = useState<ToolMetadata[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    listTools()
      .then((res) => {
        if (!active) return
        setTools(res)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Unable to load integrations.')
        setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-[var(--text-primary)]">
          Integrations &amp; Tool Registry
        </h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Registered operational tools, risk classifications, and server-side kill-switch states.
        </p>
      </div>

      {error ? <ErrorBanner message={error} /> : null}

      {loading ? (
        <div className="grid gap-4 md:grid-cols-2">
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {tools.map((tool) => (
            <Card key={tool.name}>
              <CardHeader className="flex flex-row items-center justify-between gap-2">
                <div>
                  <CardTitle className="font-mono">{tool.name}</CardTitle>
                  <CardDescription>{tool.description}</CardDescription>
                </div>
                <Badge variant={tool.enabled ? 'success' : 'neutral'}>
                  {tool.enabled ? 'Enabled' : 'Disabled'}
                </Badge>
              </CardHeader>
              <CardContent className="flex flex-wrap items-center gap-2 text-xs">
                <Badge
                  variant={
                    tool.risk_classification === 'external_write'
                      ? 'danger'
                      : tool.risk_classification === 'simulated_write'
                        ? 'governance'
                        : 'execution'
                  }
                >
                  {tool.risk_classification}
                </Badge>
                <Badge variant="neutral">v{tool.version}</Badge>
                <Badge variant="neutral">
                  {tool.requires_approval ? 'Approval Required' : 'Read-Only'}
                </Badge>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
