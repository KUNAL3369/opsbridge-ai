import { createContext } from 'react'
import type {
  AuthSessionResponse,
  UserSummary,
  WorkspaceMembershipSummary,
} from '../types/auth'

export interface AuthContextValue {
  loading: boolean
  session: AuthSessionResponse | null
  user: UserSummary | null
  activeWorkspace: WorkspaceMembershipSummary | null
  permissions: ReadonlySet<string>
  workspaceEpoch: number
  sessionNotice: string | null
  hasPermission: (permission: string) => boolean
  signIn: (email: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  refreshSession: () => Promise<void>
  switchActiveWorkspace: (workspaceId: string) => Promise<void>
  applySessionResponse: (nextSession: AuthSessionResponse) => Promise<void>
  clearSessionNotice: () => void
}

export const AuthContext = createContext<AuthContextValue | null>(null)
