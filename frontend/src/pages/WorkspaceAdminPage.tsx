import { useCallback, useEffect, useState } from 'react'
import {
  createWorkspace,
  createWorkspaceInvitation,
  listWorkspaceInvitations,
  listWorkspaceMembers,
  reissueWorkspaceInvitation,
  removeWorkspaceMember,
  revokeWorkspaceInvitation,
  setDefaultWorkspace,
  transferWorkspaceOwnership,
  updateCurrentWorkspace,
  updateWorkspaceMemberRole,
} from '../api/auth'
import { useAuth } from '../auth/AuthContext'
import {
  ROLE_LABELS,
  type WorkspaceInvitationCreatedResponse,
  type WorkspaceInvitationResponse,
  type WorkspaceMemberResponse,
  type WorkspaceRole,
} from '../types/auth'

interface WorkspaceAdminPageProps {
  onNavigate: (path: string) => void
}

export function WorkspaceAdminPage({ onNavigate }: WorkspaceAdminPageProps) {
  const {
    user,
    activeWorkspace,
    hasPermission,
    refreshSession,
    switchActiveWorkspace,
  } = useAuth()

  const canReadMembers = hasPermission('workspace:member_read')
  const canManageMembers = hasPermission('workspace:member_manage')
  const canManageInvites = hasPermission('workspace:invite_manage')
  const canUpdateSettings = hasPermission('workspace:settings_update')
  const canTransferOwner = hasPermission('workspace:transfer_owner')
  const isOwner = activeWorkspace?.role === 'owner'

  const [members, setMembers] = useState<WorkspaceMemberResponse[]>([])
  const [invitations, setInvitations] = useState<WorkspaceInvitationResponse[]>(
    [],
  )
  const [loading, setLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  // Settings form
  const [wsName, setWsName] = useState(activeWorkspace?.workspace_name ?? '')
  const [wsSlug, setWsSlug] = useState(activeWorkspace?.workspace_slug ?? '')
  const [savingSettings, setSavingSettings] = useState(false)

  // Create new workspace form
  const [newWsName, setNewWsName] = useState('')
  const [newWsSlug, setNewWsSlug] = useState('')
  const [creatingWs, setCreatingWs] = useState(false)

  // Invitation form
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<WorkspaceRole>('member')
  const [creatingInvite, setCreatingInvite] = useState(false)
  const [createdInvite, setCreatedInvite] =
    useState<WorkspaceInvitationCreatedResponse | null>(null)

  // Ownership transfer
  const [transferTargetId, setTransferTargetId] = useState('')
  const [transferring, setTransferring] = useState(false)

  const loadAdminData = useCallback(async () => {
    setLoading(true)
    setErrorMessage(null)
    try {
      if (canReadMembers) {
        const membersRes = await listWorkspaceMembers()
        setMembers(membersRes.items)
      } else {
        setMembers([])
      }
      if (canManageInvites) {
        const invRes = await listWorkspaceInvitations()
        setInvitations(invRes.items)
      } else {
        setInvitations([])
      }
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Failed to load workspace administration data.',
      )
    } finally {
      setLoading(false)
    }
  }, [canManageInvites, canReadMembers])

  useEffect(() => {
    void loadAdminData()
  }, [activeWorkspace?.workspace_id, loadAdminData])

  const handleSaveWorkspaceSettings = async (event: React.FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)
    setNotice(null)
    setSavingSettings(true)
    try {
      await updateCurrentWorkspace({
        name: wsName.trim(),
        slug: wsSlug.trim(),
      })
      await refreshSession()
      setNotice('Workspace settings updated.')
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to update workspace settings.',
      )
    } finally {
      setSavingSettings(false)
    }
  }

  const handleSetDefault = async () => {
    setErrorMessage(null)
    setNotice(null)
    try {
      await setDefaultWorkspace()
      await refreshSession()
      setNotice('Marked active workspace as your default workspace.')
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to set default workspace.',
      )
    }
  }

  const handleCreateWorkspace = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!newWsName.trim()) return
    setErrorMessage(null)
    setNotice(null)
    setCreatingWs(true)
    try {
      const created = await createWorkspace(newWsName.trim(), newWsSlug.trim())
      setNewWsName('')
      setNewWsSlug('')
      await switchActiveWorkspace(created.workspace_id)
      setNotice(
        `Created workspace "${created.workspace_name}" and switched to it as Owner.`,
      )
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to create workspace.',
      )
    } finally {
      setCreatingWs(false)
    }
  }

  const handleRoleChange = async (userId: string, role: WorkspaceRole) => {
    setErrorMessage(null)
    setNotice(null)
    try {
      await updateWorkspaceMemberRole(userId, role)
      await loadAdminData()
      setNotice('Member role updated.')
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to update role.',
      )
    }
  }

  const handleRemoveMember = async (member: WorkspaceMemberResponse) => {
    setErrorMessage(null)
    setNotice(null)
    try {
      await removeWorkspaceMember(member.user_id)
      await loadAdminData()
      setNotice(`Removed ${member.email} from this workspace.`)
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to remove member.',
      )
    }
  }

  const handleCreateInvitation = async (event: React.FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)
    setNotice(null)
    setCreatedInvite(null)
    setCreatingInvite(true)
    try {
      const created = await createWorkspaceInvitation({
        email: inviteEmail.trim(),
        role: inviteRole,
      })
      setCreatedInvite(created)
      setInviteEmail('')
      await loadAdminData()
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to create invitation.',
      )
    } finally {
      setCreatingInvite(false)
    }
  }

  const handleRevokeInvitation = async (invitationId: string) => {
    setErrorMessage(null)
    setNotice(null)
    try {
      await revokeWorkspaceInvitation(invitationId)
      await loadAdminData()
      setNotice('Invitation revoked.')
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to revoke invitation.',
      )
    }
  }

  const handleReissueInvitation = async (invitationId: string) => {
    setErrorMessage(null)
    setNotice(null)
    setCreatedInvite(null)
    try {
      const reissued = await reissueWorkspaceInvitation(invitationId)
      setCreatedInvite(reissued)
      await loadAdminData()
      setNotice(`Reissued invitation for ${reissued.email}.`)
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to reissue invitation.',
      )
    }
  }

  const handleTransferOwnership = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!transferTargetId) return
    setErrorMessage(null)
    setNotice(null)
    setTransferring(true)
    try {
      await transferWorkspaceOwnership(transferTargetId)
      setTransferTargetId('')
      await refreshSession()
      await loadAdminData()
      setNotice(
        'Workspace ownership transferred. Your role in this workspace is now Admin.',
      )
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to transfer ownership.',
      )
    } finally {
      setTransferring(false)
    }
  }

  const transferCandidates = members.filter(
    (m) => m.user_id !== user?.id && m.is_active && m.role !== 'owner',
  )

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">
            Workspace Administration
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Active workspace:{' '}
            <span className="font-semibold text-white">
              {activeWorkspace?.workspace_name ?? 'None'}
            </span>{' '}
            ({activeWorkspace ? ROLE_LABELS[activeWorkspace.role] : 'No role'})
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {activeWorkspace && !activeWorkspace.is_default ? (
            <button
              type="button"
              onClick={() => void handleSetDefault()}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Set as Default Workspace
            </button>
          ) : activeWorkspace ? (
            <span className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs text-emerald-300">
              Default Workspace
            </span>
          ) : null}
          <button
            type="button"
            onClick={() => onNavigate('/accept-invitation')}
            className="rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/20"
          >
            Redeem Invitation Token
          </button>
        </div>
      </div>

      {errorMessage ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          {errorMessage}
        </div>
      ) : null}

      {notice ? (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200"
        >
          {notice}
        </div>
      ) : null}

      {canUpdateSettings ? (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
          <h2 className="text-base font-semibold text-white">
            Workspace Settings (Owner)
          </h2>
          <form
            onSubmit={(e) => void handleSaveWorkspaceSettings(e)}
            className="mt-4 grid gap-4 sm:grid-cols-2"
          >
            <label className="block text-xs text-slate-300">
              <span>Workspace Name</span>
              <input
                type="text"
                required
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                disabled={savingSettings}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </label>
            <label className="block text-xs text-slate-300">
              <span>Workspace Slug</span>
              <input
                type="text"
                required
                value={wsSlug}
                onChange={(e) => setWsSlug(e.target.value)}
                disabled={savingSettings}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </label>
            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={savingSettings}
                className="rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-60"
              >
                {savingSettings ? 'Saving...' : 'Save Workspace Settings'}
              </button>
            </div>
          </form>
        </section>
      ) : null}

      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <h2 className="text-base font-semibold text-white">
          Workspace Members {canReadMembers ? `(${members.length})` : ''}
        </h2>
        {!canReadMembers ? (
          <p className="mt-2 text-xs text-slate-400">
            Viewer role has read-only access to operational requests and
            knowledge. Member administration is hidden.
          </p>
        ) : loading ? (
          <p className="mt-3 text-sm text-slate-400">Loading members...</p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th className="py-2 pr-4">Member</th>
                  <th className="py-2 pr-4">Email</th>
                  <th className="py-2 pr-4">Role</th>
                  <th className="py-2 pr-4">Status</th>
                  {canManageMembers ? <th className="py-2">Actions</th> : null}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {members.map((member) => {
                  const canModifyTarget =
                    canManageMembers &&
                    member.role !== 'owner' &&
                    (isOwner || member.role !== 'admin')
                  return (
                    <tr key={member.user_id}>
                      <td className="py-2.5 pr-4 font-medium text-white">
                        {member.display_name}
                        {member.user_id === user?.id ? ' (You)' : ''}
                      </td>
                      <td className="py-2.5 pr-4 text-slate-300">
                        {member.email}
                      </td>
                      <td className="py-2.5 pr-4">
                        {canModifyTarget ? (
                          <select
                            aria-label={`Role for ${member.email}`}
                            value={member.role}
                            onChange={(e) =>
                              void handleRoleChange(
                                member.user_id,
                                e.target.value as WorkspaceRole,
                              )
                            }
                            className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
                          >
                            {isOwner ? (
                              <option value="admin">Admin</option>
                            ) : null}
                            <option value="member">Member</option>
                            <option value="viewer">Viewer</option>
                          </select>
                        ) : (
                          <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
                            {ROLE_LABELS[member.role]}
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 pr-4 text-slate-300">
                        {member.is_active ? 'Active' : 'Inactive'}
                      </td>
                      {canManageMembers ? (
                        <td className="py-2.5">
                          {canModifyTarget ? (
                            <button
                              type="button"
                              onClick={() => void handleRemoveMember(member)}
                              className="rounded border border-rose-500/40 px-2.5 py-1 text-rose-300 hover:bg-rose-500/10"
                            >
                              Remove
                            </button>
                          ) : (
                            <span className="text-slate-500">Protected</span>
                          )}
                        </td>
                      ) : null}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {canManageInvites ? (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
          <h2 className="text-base font-semibold text-white">
            Controlled Invitations
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Generates a single-use hashed token and dispatches an email when a
            server-side mail provider is configured. Manual token sharing
            remains available whenever delivery is disabled or fails.
          </p>

          <form
            onSubmit={(e) => void handleCreateInvitation(e)}
            className="mt-4 flex flex-wrap items-end gap-3"
          >
            <label className="block flex-1 text-xs text-slate-300">
              <span>Invitee Email</span>
              <input
                type="email"
                required
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                disabled={creatingInvite}
                placeholder="teammate@company.com"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </label>
            <label className="block text-xs text-slate-300">
              <span>Role</span>
              <select
                aria-label="Invitation Role"
                value={inviteRole}
                onChange={(e) =>
                  setInviteRole(e.target.value as WorkspaceRole)
                }
                disabled={creatingInvite}
                className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              >
                {isOwner ? <option value="admin">Admin</option> : null}
                <option value="member">Member</option>
                <option value="viewer">Viewer</option>
              </select>
            </label>
            <button
              type="submit"
              disabled={creatingInvite}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-60"
            >
              {creatingInvite ? 'Generating...' : 'Generate Invitation'}
            </button>
          </form>

          {createdInvite ? (
            <div className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-100">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold">
                  One-time invitation created for {createdInvite.email} (
                  {ROLE_LABELS[createdInvite.role]})
                </p>
                <span className="rounded bg-slate-950/80 px-2 py-0.5 text-[11px] font-medium text-amber-200">
                  Email status: {createdInvite.delivery_status ?? 'disabled'} (
                  {createdInvite.delivery_provider ?? 'disabled'})
                </span>
              </div>
              <p className="mt-1 text-amber-200/90">
                {createdInvite.delivery_note}
              </p>
              <code className="mt-2 block break-all rounded bg-slate-950 px-3 py-2 font-mono text-amber-300">
                {createdInvite.invitation_token}
              </code>
              <p className="mt-2 text-[11px] text-amber-200/80">
                Manual accept path:{' '}
                <code className="font-mono">
                  {typeof window !== 'undefined'
                    ? `${window.location.origin}/accept-invitation?token=${createdInvite.invitation_token}`
                    : `/accept-invitation?token=${createdInvite.invitation_token}`}
                </code>
              </p>
            </div>
          ) : null}

          {invitations.length > 0 ? (
            <ul className="mt-4 space-y-2 text-xs">
              {invitations.map((inv) => (
                <li
                  key={inv.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                >
                  <div>
                    <span className="font-medium text-white">{inv.email}</span>
                    <span className="ml-2 text-slate-400">
                      {ROLE_LABELS[inv.role]} · {inv.status}
                    </span>
                    <span className="ml-2 rounded bg-slate-900 px-1.5 py-0.5 text-[11px] text-slate-300">
                      email: {inv.delivery_status ?? 'disabled'}
                      {inv.delivery_failure_category
                        ? ` (${inv.delivery_failure_category})`
                        : ''}
                    </span>
                  </div>
                  {inv.status === 'pending' || inv.status === 'expired' ? (
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => void handleReissueInvitation(inv.id)}
                        className="rounded border border-sky-500/40 px-2.5 py-1 text-sky-300 hover:bg-sky-500/10"
                      >
                        Reissue &amp; Resend
                      </button>
                      {inv.status === 'pending' ? (
                        <button
                          type="button"
                          onClick={() => void handleRevokeInvitation(inv.id)}
                          className="rounded border border-rose-500/40 px-2.5 py-1 text-rose-300 hover:bg-rose-500/10"
                        >
                          Revoke
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}

      {canTransferOwner && transferCandidates.length > 0 ? (
        <section className="rounded-xl border border-amber-500/30 bg-slate-900/70 p-6">
          <h2 className="text-base font-semibold text-white">
            Transfer Workspace Ownership (Owner Only)
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Transfers Owner privileges to an active member and changes your own
            role to Admin.
          </p>
          <form
            onSubmit={(e) => void handleTransferOwnership(e)}
            className="mt-4 flex flex-wrap items-end gap-3"
          >
            <label className="block flex-1 text-xs text-slate-300">
              <span>New Owner</span>
              <select
                aria-label="New Workspace Owner"
                value={transferTargetId}
                onChange={(e) => setTransferTargetId(e.target.value)}
                disabled={transferring}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              >
                <option value="">Select active member...</option>
                {transferCandidates.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.display_name} ({m.email}) — {ROLE_LABELS[m.role]}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              disabled={!transferTargetId || transferring}
              className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-medium text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {transferring ? 'Transferring...' : 'Transfer Ownership'}
            </button>
          </form>
        </section>
      ) : null}

      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <h2 className="text-base font-semibold text-white">
          Create New Workspace
        </h2>
        <form
          onSubmit={(e) => void handleCreateWorkspace(e)}
          className="mt-4 grid gap-4 sm:grid-cols-2"
        >
          <label className="block text-xs text-slate-300">
            <span>Workspace Name</span>
            <input
              type="text"
              required
              value={newWsName}
              onChange={(e) => setNewWsName(e.target.value)}
              disabled={creatingWs}
              placeholder="Platform Operations"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </label>
          <label className="block text-xs text-slate-300">
            <span>Optional Slug</span>
            <input
              type="text"
              value={newWsSlug}
              onChange={(e) => setNewWsSlug(e.target.value)}
              disabled={creatingWs}
              placeholder="platform-ops"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </label>
          <div className="sm:col-span-2">
            <button
              type="submit"
              disabled={creatingWs}
              className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-100 hover:bg-slate-700 disabled:opacity-60"
            >
              {creatingWs ? 'Creating Workspace...' : 'Create Workspace'}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}
