import { requestJson } from './client'
import type {
  WorkflowRunRequestInput,
  WorkflowRunResponse,
} from '../types/workflow'

export function getLatestRequestWorkflow(
  requestId: string,
): Promise<WorkflowRunResponse> {
  return requestJson<WorkflowRunResponse>(
    `/api/requests/${encodeURIComponent(requestId)}/workflow`,
  )
}

export function runRequestWorkflow(
  requestId: string,
  payload: WorkflowRunRequestInput = {},
): Promise<WorkflowRunResponse> {
  return requestJson<WorkflowRunResponse>(
    `/api/requests/${encodeURIComponent(requestId)}/workflow`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}
