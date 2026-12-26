import React from 'react'
import { useSearchParams } from 'react-router-dom'
import { CalendarDays, Clock, Receipt, Users } from 'lucide-react'

import AttendanceTab from './AttendanceTab'
import EmployeesTab from './EmployeesTab'
import LeaveTab from './LeaveTab'
import PayrollTab from './PayrollTab'

/** Module RH : personnel, pointage, congés, paie. */

type TabKey = 'employees' | 'attendance' | 'leave' | 'payroll'

const TABS: { key: TabKey; label: string; icon: React.ElementType }[] = [
  { key: 'employees', label: 'Personnel', icon: Users },
  { key: 'attendance', label: 'Pointage', icon: Clock },
  { key: 'leave', label: 'Congés', icon: CalendarDays },
  { key: 'payroll', label: 'Paie', icon: Receipt },
]

const HrPage: React.FC = () => {
  // ?tab=… permet d'arriver directement sur le bon onglet.
  const [searchParams, setSearchParams] = useSearchParams()
  const demande = searchParams.get('tab') as TabKey | null
  const [tab, setTab] = React.useState<TabKey>(
    demande && TABS.some((t) => t.key === demande) ? demande : 'employees')

  React.useEffect(() => {
    if (demande && TABS.some((t) => t.key === demande) && demande !== tab) setTab(demande)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [demande])

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">RH &amp; Paie</h1>
        <p className="text-gray-600 dark:text-gray-400">
          Dossiers du personnel, temps de travail, congés et bulletins de paie.
        </p>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-gray-200 dark:border-gray-700">
        {TABS.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => { setTab(key); setSearchParams({ tab: key }, { replace: true }) }}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm font-medium ${
              tab === key
                ? 'border-brand-600 text-brand-600 dark:border-brand-500 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400'
            }`}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        ))}
      </div>

      {tab === 'employees' && <EmployeesTab />}
      {tab === 'attendance' && <AttendanceTab />}
      {tab === 'leave' && <LeaveTab />}
      {tab === 'payroll' && <PayrollTab />}
    </div>
  )
}

export default HrPage
