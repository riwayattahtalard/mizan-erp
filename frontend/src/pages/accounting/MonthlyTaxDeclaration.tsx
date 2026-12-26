import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Download, AlertTriangle } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDT } from '../../utils/currency'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

// Déclaration mensuelle des impôts (aide au remplissage) : TVA, timbre,
// retenue à la source, TCL et total à payer, calculés depuis les données.
const MONTHS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet',
  'août', 'septembre', 'octobre', 'novembre', 'décembre']

const MonthlyTaxDeclaration: React.FC = () => {
  const { t } = useTranslation()
  const now = new Date()
  // Par défaut : le mois précédent (celui qu'on déclare).
  const [year, setYear] = useState(now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear())
  const [month, setMonth] = useState(now.getMonth() === 0 ? 12 : now.getMonth())

  const { data, isLoading } = useQuery({
    queryKey: ['monthly-tax', year, month],
    queryFn: () => apiService.getMonthlyTaxDeclaration(year, month),
  })

  // Export TEJ : en cas de refus (données fournisseurs incomplètes), le backend
  // renvoie la liste précise des fiches à corriger — on l'affiche telle quelle.
  const [tejErrors, setTejErrors] = useState<string[]>([])
  const downloadTej = async () => {
    setTejErrors([])
    try {
      await apiService.downloadTejRsXml(year, month)
    } catch (e: any) {
      try {
        const text = await e?.response?.data?.text?.()
        const body = text ? JSON.parse(text) : null
        setTejErrors(body?.details || [body?.error || t('errors.generic')])
      } catch {
        setTejErrors([t('errors.generic')])
      }
    }
  }

  const Row: React.FC<{ label: string; value: string | number; strong?: boolean; muted?: boolean }> = ({ label, value, strong, muted }) => (
    <div className={`flex justify-between py-1.5 ${strong ? 'font-semibold text-gray-900 dark:text-white' : muted ? 'text-gray-400' : 'text-gray-600 dark:text-gray-300'}`}>
      <span>{label}</span>
      <span className="tabular-nums">{formatDT(value)}</span>
    </div>
  )

  const Card: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
    <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-4">
      <h3 className="mb-2 text-sm font-semibold text-gray-800 dark:text-gray-100">{title}</h3>
      {children}
    </div>
  )

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex items-end gap-2">
          <div>
            <label className="block text-xs text-gray-500 mb-1">{t('accounting.fields.month', 'Mois')}</label>
            <select value={month} onChange={(e) => setMonth(Number(e.target.value))}
              className="rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm">
              {MONTHS.map((m, i) => <option key={i} value={i + 1}>{m}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">{t('accounting.fields.year', 'Année')}</label>
            <input type="number" value={year} onChange={(e) => setYear(Number(e.target.value))}
              className="w-24 rounded-md border border-gray-300 dark:border-gray-600 dark:bg-gray-800 px-3 py-2 text-sm" />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={downloadTej}
            title={t('accounting.monthly.tejHint', 'Fichier XML des certificats de retenue à la source (règlements fournisseurs), à déposer sur tej.finances.gov.tn — obligatoire depuis le 1er janvier 2026.')}
            className="inline-flex items-center gap-1 rounded-lg border border-brand-600 px-4 py-2 text-sm font-medium text-brand-700 hover:bg-brand-50 dark:hover:bg-brand-800/40">
            <Download className="h-4 w-4" /> {t('accounting.monthly.tej', 'Export TEJ (XML)')}
          </button>
          <button onClick={() => apiService.downloadMonthlyTaxPdf(year, month)}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700">
            <Download className="h-4 w-4" /> {t('accounting.monthly.pdf', 'Télécharger PDF')}
          </button>
        </div>
      </div>

      {/* Fiches fournisseurs à compléter avant de pouvoir générer le TEJ. */}
      {tejErrors.length > 0 && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <p className="font-semibold mb-1">{t('accounting.monthly.tejErrors', 'Export TEJ impossible — complétez d\'abord :')}</p>
          <ul className="list-disc pl-5 space-y-0.5">
            {tejErrors.map((e, i) => <li key={i}>{e}</li>)}
          </ul>
        </div>
      )}

      <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
        <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
        <span>{t('accounting.monthly.note', "Aide au remplissage calculée depuis vos données — ce n'est pas une télédéclaration officielle. L'IRPP retenu sur les salaires est inclus ; la CNSS se déclare à part, sur le bordereau trimestriel.")}</span>
      </div>

      {/* Écart entre le grand livre et les documents : ce n'est pas une erreur
          de calcul mais une pièce non comptabilisée. On l'affiche plutôt que de
          laisser la déclaration partir sur un chiffre incomplet. */}
      {data?.controle && !data.controle.is_coherent && (
        <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
          <span>
            {data.controle.message}
            {' '}({t('accounting.monthly.gap', 'écart')} : {formatDT(data.controle.ecart)})
          </span>
        </div>
      )}

      {isLoading || !data ? (
        <div className="flex justify-center py-16"><LoadingSpinner size="lg" /></div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Card title={t('accounting.monthly.vat', '1. TVA')}>
              {data.tva.taxable_base_by_rate?.length > 0 && (
                <div className="mb-2 overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="text-gray-400">
                      <tr><th className="text-left font-normal py-1">Taux</th><th className="text-right font-normal">Base HT</th><th className="text-right font-normal">TVA</th></tr>
                    </thead>
                    <tbody>
                      {data.tva.taxable_base_by_rate.map((r: any, i: number) => (
                        <tr key={i} className="text-gray-600 dark:text-gray-300">
                          <td className="py-0.5">{r.rate_label}</td>
                          <td className="text-right tabular-nums">{formatDT(r.base)}</td>
                          <td className="text-right tabular-nums">{formatDT(r.vat)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <Row label={t('accounting.monthly.collected', 'TVA collectée')} value={data.tva.collected} />
              <Row label={t('accounting.monthly.deductible', 'TVA déductible')} value={data.tva.deductible} />
              {Number(data.tva.credit) > 0
                ? <Row label={t('accounting.monthly.credit', 'Crédit de TVA reportable')} value={data.tva.credit} strong />
                : <Row label={t('accounting.monthly.payable', 'TVA à payer')} value={data.tva.payable} strong />}
            </Card>

            <Card title={t('accounting.monthly.rs', '3. Retenue à la source')}>
              <Row label={t('accounting.monthly.rsFournisseurs', 'RS opérée sur fournisseurs')} value={data.withholding_detail?.fournisseurs ?? 0} />
              <Row label={t('accounting.monthly.rsSalaires', 'IRPP retenu sur salaires')} value={data.withholding_detail?.salaires ?? 0} />
              <Row label={t('accounting.monthly.rsOperee', 'Total à reverser au Trésor')} value={data.withholding_operee} strong />
              <Row label={t('accounting.monthly.rsSubie', 'RS subie (crédit, informatif)')} value={data.withholding_subie} muted />
            </Card>

            <Card title={t('accounting.monthly.stamp', '2. Droit de timbre')}>
              <Row label={t('accounting.monthly.stampCollected', 'Timbre collecté sur factures')} value={data.stamp_duty} />
            </Card>

            <Card title={t('accounting.monthly.tcl', '4. TCL (0,2 %)')}>
              <Row label={t('accounting.monthly.tclBase', 'Base (CA local TTC)')} value={data.tcl.base_ttc} />
              <Row label={t('accounting.monthly.tclAmount', 'TCL due')} value={data.tcl.amount} strong />
            </Card>

            {data.cnss && (
              <Card title={t('accounting.monthly.cnss', '5. CNSS du mois (information)')}>
                <Row label={t('accounting.monthly.cnssEmployee', 'Part salariale')} value={data.cnss.salariale} muted />
                <Row label={t('accounting.monthly.cnssEmployer', 'Part patronale')} value={data.cnss.patronale} muted />
                <Row label={t('accounting.monthly.cnssTotal', 'Total cotisations')} value={data.cnss.total} muted />
                <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">{data.cnss.note}</p>
              </Card>
            )}
          </div>

          <div className="flex items-center justify-between rounded-xl border border-brand-200 bg-brand-50 px-5 py-4 dark:border-brand-800 dark:bg-brand-800/40">
            <span className="text-sm font-medium text-brand-800 dark:text-brand-300">
              {t('accounting.monthly.totalDue', 'Total à payer (hors salaires)')}
            </span>
            <span className="text-2xl font-bold text-brand-800 dark:text-brand-200">{formatDT(data.total_a_payer)}</span>
          </div>
        </>
      )}
    </div>
  )
}

export default MonthlyTaxDeclaration
