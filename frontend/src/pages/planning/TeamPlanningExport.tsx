import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'react-hot-toast'
import { FileDown, FileSpreadsheet } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'

interface Props {
  agentId: string
  agentName: string
}

/** Export du planning mensuel d'une équipe : mois + boutons PDF / Excel. */
const TeamPlanningExport: React.FC<Props> = ({ agentId, agentName }) => {
  const { t } = useTranslation()
  const [month, setMonth] = useState<string>(() => new Date().toISOString().slice(0, 7))
  const [loading, setLoading] = useState<'' | 'pdf' | 'xlsx'>('')

  const download = async (output: 'pdf' | 'xlsx') => {
    setLoading(output)
    try {
      await apiService.downloadTeamMonthPlanning(agentName, agentId, month, output)
    } catch {
      toast.error(t(output === 'pdf' ? 'assignment.monthPdfError' : 'assignment.monthXlsxError'))
    } finally {
      setLoading('')
    }
  }

  return (
    <div className="flex items-center gap-2">
      <input
        type="month" value={month} onChange={(e) => setMonth(e.target.value)}
        className="input w-40" aria-label={t('assignment.exportMonth')}
      />
      <Button variant="secondary" size="sm" disabled={!month || !!loading} onClick={() => download('pdf')}>
        <FileDown className="w-4 h-4 mr-1" />{t('assignment.monthPdf')}
      </Button>
      <Button variant="secondary" size="sm" disabled={!month || !!loading} onClick={() => download('xlsx')}>
        <FileSpreadsheet className="w-4 h-4 mr-1" />{t('assignment.monthXlsx')}
      </Button>
    </div>
  )
}

export default TeamPlanningExport
