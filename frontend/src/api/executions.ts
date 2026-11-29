import { requestJson } from './client'
import type {
  ExecutionCreateInput,
  ExecutionDetail,
  ExecutionListResponse,
  ExecutionMarkInterruptedInput,
  ToolMetadata,
} from '../types/execution'

export function listTools(): Promise<ToolMetadata[]> {
  return requestJson<ToolMetadata[]>('/api/tools')
}

export function getTool(toolName: string): Promise<ToolMetadata> {
  return requestJson<ToolMetadata>(
    `/api/tools/${encodeURIComponent(toolName)}`,
  )
}

export function listRequestExecutions(
  requestId: string,
): Promise<ExecutionListResponse> {
  return requestJson<ExecutionListResponse>(
    `/api/requests/${encodeURIComponent(requestId)}/executions`,
  )
}

export function createExecution(
  requestId: string,
  idempotencyKey: string,
  payload: ExecutionCreateInput,
): Promise<ExecutionDetail> {
  return requestJson<ExecutionDetail>(
    `/api/requests/${encodeURIComponent(requestId)}/executions`,
    {
      method: 'POST',
      headers: {
        'Idempotency-Key': idempotencyKey,
      },
      body: JSON.stringify(payload),
    },
  )
}

export function getExecution(executionId: string): Promise<ExecutionDetail> {
  return requestJson<ExecutionDetail>(
    `/api/executions/${encodeURIComponent(executionId)}`,
  )
}

export function markExecutionInterrupted(
  executionId: string,
  payload: ExecutionMarkInterruptedInput,
): Promise<ExecutionDetail> {
  return requestJson<ExecutionDetail>(
    `/api/executions/${encodeURIComponent(executionId)}/mark-interrupted`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}
