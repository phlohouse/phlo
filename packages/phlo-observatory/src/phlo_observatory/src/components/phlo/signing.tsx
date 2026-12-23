/** Says before someone starts whether they can sign, and what they need when they can't. */
import { useActionPermission } from '@/components/phlo/action-availability'
import { Said } from '@/components/ui/notice'

export const useSigning = () => useActionPermission('v1_signature_create')

export function SigningNote() {
  const { allowed, reason } = useSigning()
  return allowed ? (
    <Said>phlo keeps your name, the time and what you wrote.</Said>
  ) : (
    <Said tone="warn">You can’t sign this now. {reason}</Said>
  )
}
