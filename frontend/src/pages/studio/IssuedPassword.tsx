import type { OrgUser } from '../../api/types'
import { Icon } from '../../components/Icon'
import { useToast } from '../../components/Toasts'

// A temporary password is shown once, right after creating or resetting, then never again.
export function IssuedPassword({ user, onClose }: { user: OrgUser; onClose: () => void }) {
  const toast = useToast()
  const copy = () =>
    navigator.clipboard
      ?.writeText(user.temporary_password ?? '')
      .then(() => toast('success', 'Copied.'))
      .catch(() => toast('error', 'Could not copy. Select the password and copy it by hand.'))
  return (
    <div className="issued" role="status">
      <Icon name="lock" size={18} />
      <div className="issued-text">
        <strong>Temporary password for {user.username}</strong>
        <span className="text-sm">Give it to {user.name} privately. It is shown only now; they choose their own at first sign-in.</span>
      </div>
      <code className="issued-pw">{user.temporary_password}</code>
      <button type="button" className="btn btn-sm" onClick={copy}>Copy</button>
      <button type="button" className="btn btn-ghost btn-icon" title="Hide" onClick={onClose}>
        <Icon name="x" size={16} />
      </button>
    </div>
  )
}
