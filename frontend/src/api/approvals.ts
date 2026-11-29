import { requestJson } from './client'
import type {
  ApprovalCreateInput,
  ApprovalDecisionInput,
  ApprovalDetail,
  ApprovalListResponse,
  ApprovalRejectInput,
} from '../types/approval'

export function listRequestApprovals(
  requestId: string,
): Promise<ApprovalListResponse> {
  return requestJson<ApprovalListResponse>(
    `/api/requests/${encodeURIComponent(requestId)}/approvals`,
  )
}

export function createApproval(
  requestId: string,
  payload: ApprovalCreateInput,
): Promise<ApprovalDetail> {
  return requestJson<ApprovalDetail>(
    `/api/requests/${encodeURIComponent(requestId)}/approvals`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export function getApproval(approvalId: string): Promise<ApprovalDetail> {
  return requestJson<ApprovalDetail>(
    `/api/approvals/${encodeURIComponent(approvalId)}`,
  )
}

export function approveApproval(
  approvalId: string,
  payload: ApprovalDecisionInput,
): Promise<ApprovalDetail> {
  return requestJson<ApprovalDetail>(
    `/api/approvals/${encodeURIComponent(approvalId)}/approve`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export function rejectApproval(
  approvalId: string,
  payload: ApprovalRejectInput,
): Promise<ApprovalDetail> {
  return requestJson<ApprovalDetail>(
    `/api/approvals/${encodeURIComponent(approvalId)}/reject`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export function cancelApproval(
  approvalId: string,
  payload: ApprovalDecisionInput,
): Promise<ApprovalDetail> {
  return requestJson<ApprovalDetail>(
    `/api/approvals/${encodeURIComponent(approvalId)}/cancel`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}
