import React from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertTriangle, CheckCircle, Download, FileCheck2, History, RefreshCw, ShieldCheck, Upload, X,
} from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import FeatureGate from '../../../components/common/FeatureGate'
import { FEATURES } from '../../../config/features'
import { formatDateTime } from '../../../utils/date'
import { FormSection, StatusBadge } from './ui'
import { formatDate } from '../../../utils/date'

type Tone = 'green' | 'blue' | 'amber' | 'red' | 'gray' | 'purple'

const STATUS_TONE: Record<string, Tone> = {
  not_submitted: 'gray',
  submitting: 'amber',
  pending: 'blue',
  validated: 'green',
  rejected: 'red',
}

const errorMessage = (error: any, fallback: string) =>
  error?.response?.data?.error || error?.response?.data?.detail || fallback

/**
 * Facture électronique El Fatoora : statut TTN, aperçu avant signature,
 * dépôt, documents archivés et journal. Le serveur fait foi : ce panneau ne
 * fait qu'afficher ce qu'il renvoie et relayer les actions.
 */
const EInvoicePanel: React.FC<{ invoiceId: number; invoiceStatus: string }> = ({ invoiceId, invoiceStatus }) => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [previewOpen, setPreviewOpen] = React.useState(false)
  const [showEvents, setShowEvents] = React.useState(false)

  const { data: config } = useQuery({
    queryKey: ['einvoice-config'],
    queryFn: () => apiService.getEInvoiceConfig(),
    staleTime: 60_000,
  })
  const enabled = !!config?.is_enabled

  const { data: state } = useQuery({
    queryKey: ['einvoice', invoiceId],
    queryFn: () => apiService.getInvoiceEInvoice(invoiceId),
    enabled: enabled && invoiceStatus !== 'draft',
    // Tant que TTN n'a pas rendu son verdict, on regarde régulièrement.
    refetchInterval: (query: any) =>
      ['pending', 'submitting'].includes(query.state.data?.status) ? 30_000 : false,
  })

  const refreshAll = () => {
    queryClient.invalidateQueries({ queryKey: ['einvoice', invoiceId] })
    queryClient.invalidateQueries({ queryKey: ['invoice', String(invoiceId)] })
    queryClient.invalidateQueries({ queryKey: ['invoices'] })
  }

  const refresh = useMutation({
    mutationFn: () => apiService.refreshInvoiceEInvoice(invoiceId),
    onSuccess: (data: any) => {
      refreshAll()
      if (data.status === 'validated') toast.success(t('billing.einvoice.validated', 'Facture validée par TTN'))
      else if (data.status === 'rejected') toast.error(t('billing.einvoice.rejected', 'Facture rejetée par TTN'))
      else toast(t('billing.einvoice.stillPending', 'Toujours en attente du verdict de TTN'))
    },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  const retry = useMutation({
    mutationFn: () => apiService.submitInvoiceEInvoice(invoiceId),
    onSuccess: () => { refreshAll(); toast.success(t('billing.einvoice.retried', 'Nouvelle tentative de dépôt lancée')) },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  const verify = useMutation({
    mutationFn: (docId: number) => apiService.verifyEInvoiceDocument(invoiceId, docId),
    onSuccess: (result: any) => {
      queryClient.invalidateQueries({ queryKey: ['einvoice', invoiceId] })
      if (result.valid) {
        toast.success(t('billing.einvoice.signatureValid', 'Signature valide ({{level}}) — document intact', { level: result.level }))
      } else {
        toast.error(`${t('billing.einvoice.signatureInvalid', 'Signature invalide')} : ${(result.errors || []).join(' ; ')}`)
      }
    },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  if (!config) return null

  return (
    <FeatureGate feature={FEATURES.billing.teif}>
      <FormSection icon={ShieldCheck} title={t('billing.einvoice.title', 'Facture électronique')}
        description="El Fatoora — TTN" accent="purple">
        {!enabled ? (
          <p className="text-sm text-gray-600 dark:text-gray-400">
            {t('billing.einvoice.disabled', 'La facture électronique n’est pas activée.')}{' '}
            <Link to="/billing/settings/einvoice" className="font-medium text-brand-600 underline">
              {t('billing.einvoice.configure', 'Configurer')}
            </Link>
          </p>
        ) : invoiceStatus === 'draft' ? (
          <p className="text-sm text-gray-600 dark:text-gray-400">
            {t('billing.einvoice.confirmFirst', 'Confirmez la facture (numéro légal) avant de la déposer sur El Fatoora.')}
          </p>
        ) : !state ? null : (
          <div className="space-y-4">
            {config.environment !== 'production' && (
              <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                {config.environment === 'simulation'
                  ? t('billing.einvoice.simulationMode', 'Mode simulation : rien n’est envoyé à TTN.')
                  : t('billing.einvoice.testMode', 'Pré-production TTN : dépôts sans valeur fiscale.')}
              </p>
            )}

            <div className="flex items-center justify-between">
              <StatusBadge tone={STATUS_TONE[state.status] || 'gray'}
                label={String(t(`billing.einvoice.status.${state.status}`, { defaultValue: state.status_label }))} />
              {state.attempts > 1 && state.status === 'submitting' && (
                <span className="text-xs text-gray-500">
                  {t('billing.einvoice.attempts', '{{count}} tentatives', { count: state.attempts })}
                </span>
              )}
            </div>

            {state.reference && (
              <div className="text-sm">
                <p className="text-gray-600 dark:text-gray-400">{t('billing.einvoice.reference', 'Référence TTN')}</p>
                <p className="break-all font-mono font-semibold">{state.reference}</p>
                {state.validated_at && (
                  <p className="text-xs text-gray-500">{formatDateTime(state.validated_at)}</p>
                )}
              </div>
            )}

            {state.status === 'rejected' && state.rejection_reason && (
              <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
                <p className="mb-1 flex items-center gap-1.5 font-semibold">
                  <AlertTriangle className="h-4 w-4" /> {t('billing.einvoice.rejectionReason', 'Motif du rejet')}
                </p>
                <p className="whitespace-pre-line">{state.rejection_reason}</p>
              </div>
            )}

            {state.can_submit && state.status !== 'submitting' && (
              <Button variant="primary" className="w-full" onClick={() => setPreviewOpen(true)}>
                <Upload className="mr-2 h-4 w-4" />
                {state.status === 'rejected'
                  ? t('billing.einvoice.resubmit', 'Corriger et redéposer')
                  : t('billing.einvoice.submit', 'Déposer sur El Fatoora')}
              </Button>
            )}
            {state.status === 'submitting' && (
              <Button variant="outline" className="w-full" onClick={() => retry.mutate()} disabled={retry.isPending}>
                <RefreshCw className={`mr-2 h-4 w-4 ${retry.isPending ? 'animate-spin' : ''}`} />
                {t('billing.einvoice.retryNow', 'Réessayer le dépôt maintenant')}
              </Button>
            )}
            {state.status === 'pending' && (
              <Button variant="outline" className="w-full" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
                <RefreshCw className={`mr-2 h-4 w-4 ${refresh.isPending ? 'animate-spin' : ''}`} />
                {t('billing.einvoice.refresh', 'Interroger TTN')}
              </Button>
            )}

            {config.certificate?.installed && config.signer_type !== 'digigo' && (
              <Button variant="outline" className="w-full"
                onClick={() => apiService.downloadSignedInvoicePdf(invoiceId).catch((error: any) =>
                  toast.error(errorMessage(error, t('errors.generic'))))}>
                <FileCheck2 className="mr-2 h-4 w-4" />
                {t('billing.einvoice.signedPdf', 'PDF signé (PAdES)')}
              </Button>
            )}

            {state.documents?.length > 0 && (
              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">
                  {t('billing.einvoice.documents', 'Documents archivés')}
                </p>
                <ul className="space-y-2">
                  {state.documents.map((doc: any) => (
                    <li key={doc.id} className="rounded-md border border-gray-200 px-3 py-2 text-sm dark:border-gray-700">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium">
                          {doc.kind_label} {doc.version > 1 ? `v${doc.version}` : ''}
                          {doc.signature_level && (
                            <span className="ml-1 text-xs text-gray-500">XAdES-{doc.signature_level}</span>
                          )}
                        </span>
                        <span className="flex gap-1">
                          <button type="button" title={t('billing.einvoice.verify', 'Vérifier la signature')}
                            className="rounded p-1 text-gray-500 hover:bg-gray-100 hover:text-green-600 dark:hover:bg-gray-700"
                            onClick={() => verify.mutate(doc.id)} disabled={verify.isPending}>
                            <FileCheck2 className="h-4 w-4" />
                          </button>
                          <button type="button" title={t('billing.einvoice.download', 'Télécharger le XML')}
                            className="rounded p-1 text-gray-500 hover:bg-gray-100 hover:text-brand-600 dark:hover:bg-gray-700"
                            onClick={() => apiService.downloadEInvoiceDocument(invoiceId, doc.id)}>
                            <Download className="h-4 w-4" />
                          </button>
                        </span>
                      </div>
                      <p className="mt-0.5 break-all font-mono text-[10px] text-gray-400" title="SHA-256">{doc.sha256}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {state.events?.length > 0 && (
              <div>
                <button type="button" onClick={() => setShowEvents(!showEvents)}
                  className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-gray-500 hover:text-gray-700">
                  <History className="h-3.5 w-3.5" />
                  {t('billing.einvoice.history', 'Journal')} ({state.events.length})
                </button>
                {showEvents && (
                  <ol className="mt-2 space-y-2 border-l border-gray-200 pl-3 dark:border-gray-700">
                    {state.events.map((event: any) => (
                      <li key={event.id} className="text-xs">
                        <p className="font-medium text-gray-800 dark:text-gray-200">{event.kind_label}</p>
                        {event.message && <p className="text-gray-600 dark:text-gray-400">{event.message}</p>}
                        <p className="text-gray-400">
                          {formatDateTime(event.created_at)} — {event.actor_name}
                          {event.cert_serial && ` — cert. ${event.cert_serial}`}
                        </p>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )}
          </div>
        )}
      </FormSection>

      {previewOpen && (
        <EInvoicePreviewModal invoiceId={invoiceId} onClose={() => setPreviewOpen(false)}
          onSubmitted={() => { setPreviewOpen(false); refreshAll() }} />
      )}
    </FeatureGate>
  )
}

/**
 * Aperçu avant signature (WYSIWYS) : tout ce qui est affiché est relu dans le
 * XML qui va être signé, et le dépôt est lié à l'empreinte de ce XML. Si la
 * facture change entre l'aperçu et le clic, le serveur refuse de signer.
 */
const EInvoicePreviewModal: React.FC<{
  invoiceId: number
  onClose: () => void
  onSubmitted: () => void
}> = ({ invoiceId, onClose, onSubmitted }) => {
  const { t } = useTranslation()
  const [checked, setChecked] = React.useState(false)

  const { data: preview, isLoading, error } = useQuery({
    queryKey: ['einvoice-preview', invoiceId],
    queryFn: () => apiService.previewInvoiceEInvoice(invoiceId),
    gcTime: 0,
  })

  const submit = useMutation({
    mutationFn: () => apiService.submitInvoiceEInvoice(invoiceId, preview.document_hash),
    onSuccess: (data: any) => {
      if (data.outcome === 'redirect' && data.redirect_url) {
        // DigiGo : l'utilisateur autorise la signature par OTP chez TunTrust,
        // puis revient sur /billing/einvoice/digigo qui finalise le dépôt.
        toast(t('billing.einvoice.digigoRedirect', 'Redirection vers DigiGo pour autoriser la signature…'))
        window.location.assign(data.redirect_url)
        return
      }
      const messages: Record<string, string> = {
        submitted: t('billing.einvoice.submitted', 'Facture signée et déposée : en attente du verdict de TTN'),
        adopted: t('billing.einvoice.submitted', 'Facture signée et déposée : en attente du verdict de TTN'),
        retry: t('billing.einvoice.willRetry', 'TTN injoignable : la facture est signée, le dépôt sera retenté automatiquement'),
        rejected: t('billing.einvoice.rejected', 'Facture rejetée par TTN'),
      }
      const notify = data.outcome === 'rejected' ? toast.error : data.outcome === 'retry' ? toast : toast.success
      notify(messages[data.outcome] || messages.submitted)
      onSubmitted()
    },
    onError: (err: any) => toast.error(errorMessage(err, t('errors.generic'))),
  })

  const s = preview?.summary
  const blocking = preview && !preview.ok

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-lg bg-white shadow-xl dark:bg-gray-800">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-gray-100">
            {t('billing.einvoice.previewTitle', 'Vérifier avant de signer')}
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>

        <div className="space-y-4 px-5 py-4 text-sm">
          {isLoading && <p className="text-gray-500">{t('common.loading')}</p>}
          {error && (
            <p className="rounded-md bg-red-50 px-3 py-2 text-red-800">{errorMessage(error, t('errors.generic'))}</p>
          )}

          {s && (
            <>
              <p className="rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-900 dark:bg-blue-500/10 dark:text-blue-200">
                {t('billing.einvoice.previewExplain',
                  'Voici exactement ce qui sera signé avec le certificat de la société et transmis à TTN. Une fois déposée, la facture ne pourra plus être modifiée : seul un avoir pourra la corriger.')}
              </p>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <p className="text-xs text-gray-500">{s.document_label}</p>
                  <p className="font-semibold">{s.number}</p>
                  <p className="text-xs text-gray-500">
                    {t('billing.einvoice.issued', 'Émise le')} {formatDate(s.issue_date)}
                    {s.due_date && ` — ${t('billing.einvoice.due', 'échéance')} ${s.due_date}`}
                  </p>
                  {s.references?.map((r: any) => (
                    <p key={r.value} className="text-xs text-gray-500">
                      {t('billing.einvoice.originalInvoice', 'Facture d’origine')} : {r.value}
                    </p>
                  ))}
                </div>
                <div className="text-right">
                  <p className="text-xs text-gray-500">{t('billing.einvoice.totalTtc', 'Total TTC')}</p>
                  <p className="text-xl font-bold">{s.total_ttc} {s.currency}</p>
                  {s.total_ttc_words && <p className="text-xs italic text-gray-500">{s.total_ttc_words}</p>}
                </div>
                {(['supplier', 'buyer'] as const).map((role) => (
                  <div key={role} className="rounded-md border border-gray-200 px-3 py-2 dark:border-gray-700">
                    <p className="text-xs text-gray-500">
                      {role === 'supplier' ? t('billing.einvoice.supplier', 'Fournisseur') : t('billing.einvoice.buyer', 'Client')}
                    </p>
                    <p className="font-medium">{s[role]?.name}</p>
                    <p className="font-mono text-xs">{s[role]?.identifier} <span className="text-gray-400">({s[role]?.identifier_type})</span></p>
                  </div>
                ))}
              </div>

              <table className="w-full text-xs">
                <thead className="bg-gray-50 dark:bg-gray-700/40">
                  <tr>
                    <th className="px-2 py-1.5 text-left">{t('billing.invoices.itemDescription')}</th>
                    <th className="px-2 py-1.5 text-right">{t('billing.invoices.quantity')}</th>
                    <th className="px-2 py-1.5 text-right">{t('billing.invoices.unitPrice')}</th>
                    <th className="px-2 py-1.5 text-right">{t('billing.einvoice.discount', 'Remise')}</th>
                    <th className="px-2 py-1.5 text-right">TVA</th>
                    <th className="px-2 py-1.5 text-right">{t('billing.einvoice.totalHt', 'Total HT')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {s.lines.map((line: any, index: number) => (
                    <tr key={index}>
                      <td className="px-2 py-1.5">{line.description}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{line.quantity}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{line.unit_price}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{line.discount_percent !== '0' ? `${line.discount_percent} %` : ''}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{line.tax_rate} %</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{line.total_ht}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="ml-auto w-full max-w-xs space-y-1 text-xs">
                <div className="flex justify-between"><span>{t('billing.einvoice.totalHt', 'Total HT')}</span><span className="tabular-nums">{s.total_ht}</span></div>
                {s.taxes.map((tax: any, index: number) => (
                  <div key={index} className="flex justify-between text-gray-600 dark:text-gray-400">
                    <span>{tax.name}{tax.rate !== '0' ? ` ${tax.rate} %` : ''}</span>
                    <span className="tabular-nums">{tax.amount}</span>
                  </div>
                ))}
                <div className="flex justify-between border-t pt-1 font-semibold"><span>TTC</span><span className="tabular-nums">{s.total_ttc}</span></div>
              </div>

              {[...(preview.errors || []), ...(preview.differences || [])].length > 0 && (
                <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
                  <p className="mb-1 font-semibold">{t('billing.einvoice.blocking', 'À corriger avant le dépôt')}</p>
                  <ul className="list-disc pl-4">
                    {[...preview.errors, ...preview.differences].map((e: string) => <li key={e}>{e}</li>)}
                  </ul>
                </div>
              )}
              {preview.warnings?.length > 0 && (
                <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                  <ul className="list-disc pl-4">{preview.warnings.map((w: string) => <li key={w}>{w}</li>)}</ul>
                </div>
              )}

              <p className="break-all font-mono text-[10px] text-gray-400">SHA-256 : {preview.document_hash}</p>

              {!blocking && (
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-0.5" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
                  <span>{t('billing.einvoice.confirmCheck', 'J’ai vérifié ce document et je le signe au nom de la société.')}</span>
                </label>
              )}
            </>
          )}

          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
            <Button variant="primary" onClick={() => submit.mutate()}
              disabled={!s || blocking || !checked || submit.isPending}>
              <CheckCircle className="mr-2 h-4 w-4" />
              {submit.isPending ? t('billing.einvoice.signing', 'Signature et dépôt…') : t('billing.einvoice.signAndSubmit', 'Signer et déposer')}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default EInvoicePanel
