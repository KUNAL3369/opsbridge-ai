import {
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import {
  getCurrentWorkspace,
  getMe,
  login as loginRequest,
  logout as logoutRequest,
  switchWorkspace as switchWorkspaceRequest,
} from '../api/auth'
import {
  setApiWorkspaceId,
  setOnUnauthorizedCallback,
} from '../api/client'
import type {
  AuthSessionResponse,
  UserSummary,
  WorkspaceMembershipSummary,
  WorkspaceRole,
} from '../types/auth'
import { AuthContext, type AuthContextValue } from './authContextDef'

const ROLE_FALLBACK_PERMISSIONS: Record<WorkspaceRole, string[]> = {
  viewer: [
    'request:read',
    'knowledge:read',
    'knowledge:search',
    'workflow:read',
    'approval:read',
    'tool:read',
    'execution:read',
  ],
  member: [
    'request:read',
    'knowledge:read',
    'knowledge:search',
    'workflow:read',
    'approval:read',
    'tool:read',
    'execution:read',
    'request:create',
    'request:update',
    'request:analyze',
    'knowledge:upload',
    'workflow:run',
    'approval:create',
    'approval:cancel',
    'execution:run_read_only',
    'workspace:member_read',
  ],
  admin: [
    'request:read',
    'knowledge:read',
    'knowledge:search',
    'workflow:read',
    'approval:read',
    'tool:read',
    'execution:read',
    'request:create',
    'request:update',
    'request:analyze',
    'knowledge:upload',
    'workflow:run',
    'approval:create',
    'approval:cancel',
    'execution:run_read_only',
    'workspace:member_read',
    'knowledge:delete',
    'approval:decide',
    'execution:run_write',
    'execution:recover',
    'workspace:member_manage',
    'workspace:invite_manage',
  ],
  owner: [
    'request:read',
    'knowledge:read',
    'knowledge:search',
    'workflow:read',
    'approval:read',
    'tool:read',
    'execution:read',
    'request:create',
    'request:update',
    'request:analyze',
    'knowledge:upload',
    'workflow:run',
    'approval:create',
    'approval:cancel',
    'execution:run_read_only',
    'workspace:member_read',
    'knowledge:delete',
    'approval:decide',
    'execution:run_write',
    'execution:recover',
    'workspace:member_manage',
    'workspace:invite_manage',
    'workspace:settings_update',
    'workspace:transfer_owner',
  ],
}

// Context definition is exported from ./authContextDef to preserve Vite Fast Refresh boundaries.

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true)
  const [session, setSession] = useState<AuthSessionResponse | null>(null)
  const [permissionsList, setPermissionsList] = useState<string[]>([])
  const [workspaceEpoch, setWorkspaceEpoch] = useState(0)
  const [sessionNotice, setSessionNotice] = useState<string | null>(null)

  const syncPermissionsForSession = useCallback(
    async (nextSession: AuthSessionResponse | null) => {
      if (!nextSession || !nextSession.active_workspace_id) {
        setApiWorkspaceId(null)
        setPermissionsList([])
        return
      }
      setApiWorkspaceId(nextSession.active_workspace_id)
      try {
        const wsDetails = await getCurrentWorkspace()
        setPermissionsList(wsDetails.permissions)
      } catch {
        const role = nextSession.active_workspace?.role
        setPermissionsList(role ? ROLE_FALLBACK_PERMISSIONS[role] : [])
      }
    },
    [],
  )

  useEffect(() => {
    setOnUnauthorizedCallback(() => {
      setApiWorkspaceId(null)
      setSession(null)
      setPermissionsList([])
      setSessionNotice('Your session expired. Please sign in again.')
    })
    return () => setOnUnauthorizedCallback(null)
  }, [])

  useEffect(() => {
    let active = true
    getMe()
      .then(async (me) => {
        if (!active) return
        setSession(me)
        await syncPermissionsForSession(me)
      })
      .catch(() => {
        if (!active) return
        setApiWorkspaceId(null)
        setSession(null)
        setPermissionsList([])
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
    }
  }, [syncPermissionsForSession])

  const applySessionResponse = useCallback(
    async (nextSession: AuthSessionResponse) => {
      setSession(nextSession)
      setSessionNotice(null)
      await syncPermissionsForSession(nextSession)
      setWorkspaceEpoch((prev) => prev + 1)
    },
    [syncPermissionsForSession],
  )

  const signIn = useCallback(
    async (email: string, password: string) => {
      const nextSession = await loginRequest(email, password)
      await applySessionResponse(nextSession)
    },
    [applySessionResponse],
  )

  const signOut = useCallback(async () => {
    try {
      await logoutRequest()
    } finally {
      setApiWorkspaceId(null)
      setSession(null)
      setPermissionsList([])
      setSessionNotice(null)
      setWorkspaceEpoch((prev) => prev + 1)
    }
  }, [])

  const refreshSession = useCallback(async () => {
    const me = await getMe()
    setSession(me)
    await syncPermissionsForSession(me)
  }, [syncPermissionsForSession])

  const switchActiveWorkspace = useCallback(
    async (workspaceId: string) => {
      const updated = await switchWorkspaceRequest(workspaceId)
      await applySessionResponse(updated)
    },
    [applySessionResponse],
  )

  const clearSessionNotice = useCallback(() => {
    setSessionNotice(null)
  }, [])

  const permissions = useMemo(
    () => new Set<string>(permissionsList),
    [permissionsList],
  )

  const hasPermission = useCallback(
    (permission: string) => permissions.has(permission),
    [permissions],
  )

  const value: AuthContextValue = {
    loading,
    session,
    user: session?.user ?? null,
    activeWorkspace: session?.active_workspace ?? null,
    permissions,
    workspaceEpoch,
    sessionNotice,
    hasPermission,
    signIn,
    signOut,
    refreshSession,
    switchActiveWorkspace,
    applySessionResponse,
    clearSessionNotice,
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider')
  }
  return ctx
}

/**
 * Safe hook for components that may render inside isolated Vitest unit tests
 * without an AuthProvider wrapper (defaults to Owner-level permissions in isolated mocks).
 */
export function useOptionalAuth(): {
  user: UserSummary | null
  activeWorkspace: WorkspaceMembershipSummary | null
  hasPermission: (permission: string) => boolean
  isAuthenticatedContext: boolean
} {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    return {
      user: null,
      activeWorkspace: null,
      hasPermission: () => true,
      isAuthenticatedContext: false,
    }
  }
  return {
    user: ctx.user,
    activeWorkspace: ctx.activeWorkspace,
    hasPermission: ctx.hasPermission,
    isAuthenticatedContext: Boolean(ctx.user),
  }
}
