import React from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { toast } from 'react-hot-toast'
import { AlertTriangle, ShieldCheck } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

/**
 * Page de retour DigiGo (URL enregistrée chez TunTrust). DigiGo y renvoie le
 * navigateur avec `?token=…` une fois la signature autorisée par OTP ; on
 * transmet ce jeton au serveur, qui termine la signature et dépose la facture.
 */
const EInvoiceDigigoReturn: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const token = params.get('token')
  const [error, setError] = React.useState<string | null>(token ? null : t('billing.einvoice.digigoNoToken', 'Aucun jeton DigiGo reçu.'))
  const started = React.useRef(false)

  React.useEffect(() => {
    // Le jeton est à usage unique : une seule transmission, même en mode strict.
    if (!token || started.current) return
    started.current = true
    apiService.completeDigigoSignature(token)
      .then((data: any) => {
        toast.success(data.outcome === 'retry'
          ? t('billing.einvoice.willRetry', 'TTN injoignable : la facture est signée, le dépôt sera retenté automatiquement')
          : t('billing.einvoice.submitted', 'Facture signée et déposée : en attente du verdict de TTN'))
        navigate(`/billing/invoices/${data.invoice_id}`, { replace: true })
      })
      .catch((err: any) => setError(err?.response?.data?.error || t('errors.generic')))
  }, [token, navigate, t])

  return (
    <div className="mx-auto mt-16 max-w-md rounded-xl border border-gray-200 bg-white p-6 text-center shadow-sm dark:border-gray-700 dark:bg-gray-800">
      {error ? (
        <>
          <AlertTriangle className="mx-auto mb-3 h-10 w-10 text-red-500" />
          <p className="mb-4 text-sm text-gray-700 dark:text-gray-300">{error}</p>
          <Link to="/billing/invoices"><Button variant="outline">{t('billing.invoices.backToList')}</Button></Link>
        </>
      ) : (
        <>
          <ShieldCheck className="mx-auto mb-3 h-10 w-10 text-purple-600" />
          <p className="mb-4 text-sm text-gray-700 dark:text-gray-300">
            {t('billing.einvoice.digigoCompleting', 'Signature DigiGo autorisée : finalisation et dépôt sur El Fatoora…')}
          </p>
          <LoadingSpinner size="lg" />
        </>
      )}
    </div>
  )
}

export default EInvoiceDigigoReturn
