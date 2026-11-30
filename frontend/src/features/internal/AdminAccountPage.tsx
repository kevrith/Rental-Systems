import { PageHeader } from '@/components/PageHeader'
import { ProfileSettings, SecuritySettings, SessionsSettings } from '@/features/settings/SettingsPage'

const SECTIONS = [
  { title: 'Profile', Panel: ProfileSettings },
  { title: 'Password and security', Panel: SecuritySettings },
  { title: 'Sessions and passkeys', Panel: SessionsSettings },
]

/** A staff member's own account: the same panels customers have, on one screen. */
export function AdminAccountPage() {
  return (
    <div className="max-w-2xl">
      <PageHeader title="My account" />
      <div className="space-y-8">
        {SECTIONS.map(({ title, Panel }) => (
          <section key={title}>
            <h2 className="mb-3 text-base font-semibold text-slate-900">{title}</h2>
            <Panel />
          </section>
        ))}
      </div>
    </div>
  )
}
