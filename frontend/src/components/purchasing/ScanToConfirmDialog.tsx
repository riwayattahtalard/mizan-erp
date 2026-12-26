import React from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Check, Loader2, X } from 'lucide-react'

import apiService from '../../services/api'

/**
 * Scan d'une facture fournisseur, confirmé sans passer par le formulaire.
 *
 * Le serveur lit le document, prépare la saisie entière et rend un
 * récapitulatif. Ici on ne fait qu'afficher ce récapitulatif et renvoyer
 * l'identifiant de la proposition : **la charge utile n'est jamais reconstruite
 * côté client**, c'est ce qui garantit que ce qui s'enregistre est exactement
 * ce que l'utilisateur a lu.
 *
 * Quand le document est illisible (fournisseur non reconnu, numéro absent), on
 * ne bloque pas : on remonte les champs partiels pour que l'appelant bascule
 * sur le formulaire classique, déjà pré-rempli.
 */

type Proposal = {
  id: number
  recapitulatif: string
}

type Props = {
  file: File
  supplierId?: number
  onConfirmed: () => void
  onFallback: (champs: Record<string, any>, message: string) => void
  onClose: () => void
}

const ScanToConfirmDialog: React.FC<Props> = ({
  file, supplierId, onConfirmed, onFallback, onClose,
}) => {
  const { t } = useTranslation()
  const [proposal, setProposal] = React.useState<Proposal | null>(null)
  const [busy, setBusy] = React.useState(true)
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => {
    let cancelled = false
    apiService
      .proposePurchaseInvoiceFromScan(file, supplierId)
      .then((data) => {
        if (cancelled) return
        setProposal({
          id: data.action_proposee.id,
          recapitulatif: data.action_proposee.recapitulatif,
        })
      })
      .catch((e: any) => {
        if (cancelled) return
        const body = e?.response?.data
        // 422 : le document a été lu mais il manque de quoi enregistrer. Le
        // formulaire pré-rempli est une meilleure réponse qu'un message d'échec.
        if (e?.response?.status === 422 && body?.champs) {
          onFallback(body.champs, body.error)
          onClose()
          return
        }
        setError(body?.error || t('purchasing.ocr.failed', 'Lecture du document impossible.'))
      })
      .finally(() => {
        if (!cancelled) setBusy(false)
      })
    return () => {
      cancelled = true
    }
  }, [file, supplierId, onFallback, onClose, t])

  const confirm = async () => {
    if (!proposal) return
    setBusy(true)
    try {
      await apiService.confirmAiAction(proposal.id)
      onConfirmed()
      onClose()
    } catch (e: any) {
      setError(e?.response?.data?.error || t('common.error', 'Une erreur est survenue.'))
      setBusy(false)
    }
  }

  const cancel = async () => {
    // On annule la proposition côté serveur plutôt que de la laisser expirer :
    // le journal doit montrer un refus, pas un oubli.
    if (proposal) await apiService.cancelAiAction(proposal.id).catch(() => undefined)
    onClose()
  }

  const doublon = proposal?.recapitulatif.includes('⚠️')

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-2xl rounded-2xl bg-white shadow-xl dark:bg-gray-800">
        <div className="flex items-center justify-between border-b border-gray-100 px-5 py-4 dark:border-gray-700">
          <h3 className="font-semibold text-gray-900 dark:text-white">
            {t('purchasing.ocr.confirmTitle', 'Facture lue — à confirmer')}
          </h3>
          <button onClick={cancel} className="text-gray-400 hover:text-gray-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="px-5 py-4">
          {busy && !proposal && !error && (
            <p className="flex items-center gap-2 py-6 text-sm text-gray-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('purchasing.ocr.scanning', 'Lecture du document…')}
            </p>
          )}

          {error && (
            <p className="flex items-start gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-500/10 dark:text-red-300">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              {error}
            </p>
          )}

          {proposal && (
            <>
              {doublon && (
                <p className="mb-3 flex items-start gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  {t('purchasing.ocr.duplicateWarning',
                    'Cette facture semble déjà enregistrée. Vérifie avant de confirmer.')}
                </p>
              )}
              {/* Le récapitulatif est rendu tel quel : c'est le texte que le
                  serveur a préparé, et c'est lui qui fait foi. */}
              <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-gray-50 p-4 font-sans text-sm leading-relaxed text-gray-800 dark:bg-gray-900 dark:text-gray-200">
                {proposal.recapitulatif}
              </pre>
            </>
          )}
        </div>

        <div className="flex justify-end gap-2 border-t border-gray-100 px-5 py-4 dark:border-gray-700">
          <button
            onClick={cancel}
            className="rounded-lg border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700"
          >
            {t('common.cancel', 'Annuler')}
          </button>
          <button
            onClick={confirm}
            disabled={!proposal || busy}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm text-white hover:bg-brand-700 disabled:opacity-60"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
            {t('purchasing.ocr.confirmSave', 'Enregistrer la facture')}
          </button>
        </div>
      </div>
    </div>
  )
}

export default ScanToConfirmDialog
