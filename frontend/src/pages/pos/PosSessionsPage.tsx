import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, ArrowDownLeft, ArrowUpRight, Lock, Receipt } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'

/**
 * Sessions de caisse et rapports Z.
 *
 * L'écran de clôture demande le comptage **avant** d'afficher l'attendu :
 * montrer le chiffre à atteindre transformerait le comptage en recopie, et
 * l'écart — le seul signal d'un problème de tiroir — ne remonterait jamais.
 */

const LIBELLES_MODES: Record<string, string> = {
  cash: 'Espèces',
  card: 'Carte bancaire',
  check: 'Chèque',
  transfer: 'Virement',
  voucher: 'Bons',
  credit: 'À crédit',
}

const PosSessionsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const actif = Boolean(currentCompany)
  const [ouverte, setOuverte] = useState<number | null>(null)

  const sessionsQuery = useQuery({
    queryKey: ['pos-sessions'],
    queryFn: () => apiService.getPosSessions(),
    enabled: actif,
  })
  const sessions = sessionsQuery.data || []

  const selection = useMemo(
    () => sessions.find((s: any) => s.id === ouverte) || null,
    [sessions, ouverte],
  )

  if (!actif) {
    return <div className="card"><div className="card-content">Sélectionnez une société.</div></div>
  }
  if (sessionsQuery.isLoading) return <LoadingSpinner />

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="card-content">
          <h2 className="text-lg font-semibold mb-1">Sessions de caisse</h2>
          <p className="text-sm text-gray-600 dark:text-gray-400">
            Une session est une journée de caisse : ouverte avec un fond, clôturée
            avec un comptage. La clôture écrit la recette en comptabilité — une
            écriture par session, et non une par ticket.
          </p>
        </div>
      </div>

      <div className="card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-gray-500 border-b border-mist-200 dark:border-ink-700">
            <tr>
              <th className="px-4 py-2">Caisse</th>
              <th className="px-4 py-2">Session</th>
              <th className="px-4 py-2">Ouverte</th>
              <th className="px-4 py-2 text-right">Fond</th>
              <th className="px-4 py-2 text-right">Compté</th>
              <th className="px-4 py-2 text-right">Écart</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-mist-100 dark:divide-ink-800">
            {sessions.map((s: any) => {
              const ecart = s.cash_difference === null ? null : Number(s.cash_difference)
              return (
                <tr key={s.id} className="hover:bg-mist-50 dark:hover:bg-ink-800/50">
                  <td className="px-4 py-2">{s.register_name}</td>
                  <td className="px-4 py-2">S{s.number}</td>
                  <td className="px-4 py-2">
                    {new Date(s.opened_at).toLocaleString('fr-FR')}
                  </td>
                  <td className="px-4 py-2 text-right">{formatDT(Number(s.opening_float))}</td>
                  <td className="px-4 py-2 text-right">
                    {s.counted_cash === null ? '—' : formatDT(Number(s.counted_cash))}
                  </td>
                  <td className={`px-4 py-2 text-right font-medium ${
                    ecart === null ? '' : ecart === 0
                      ? 'text-green-700 dark:text-green-400'
                      : 'text-red-700 dark:text-red-400'
                  }`}>
                    {ecart === null ? '—' : formatDT(ecart)}
                  </td>
                  <td className="px-4 py-2 text-right">
                    <button
                      type="button"
                      className="text-brand-600 hover:underline"
                      onClick={() => setOuverte(s.id === ouverte ? null : s.id)}
                    >
                      {s.status === 'open' ? 'Clôturer' : 'Voir le Z'}
                    </button>
                  </td>
                </tr>
              )
            })}
            {sessions.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-gray-500">
                  Aucune session. Ouvrez une caisse depuis l'écran de vente.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {selection && (
        <DetailSession
          session={selection}
          onClose={() => {
            queryClient.invalidateQueries({ queryKey: ['pos-sessions'] })
            queryClient.invalidateQueries({ queryKey: ['pos-registers'] })
          }}
        />
      )}
    </div>
  )
}

const DetailSession: React.FC<{ session: any; onClose: () => void }> = ({ session, onClose }) => {
  const queryClient = useQueryClient()
  const [compte, setCompte] = useState('')
  const [note, setNote] = useState('')
  const [mouvement, setMouvement] = useState({ kind: 'out', amount: '', reason: '' })
  const ouverte = session.status === 'open'

  const zQuery = useQuery({
    queryKey: ['pos-z', session.id],
    queryFn: () => apiService.getPosZ(session.id),
  })
  const mouvementsQuery = useQuery({
    queryKey: ['pos-cash-movements', session.id],
    queryFn: () => apiService.getPosCashMovements(session.id),
  })

  const cloturer = useMutation({
    mutationFn: () => apiService.closePosSession(session.id, compte, note),
    onSuccess: () => {
      toast.success('Caisse clôturée')
      queryClient.invalidateQueries({ queryKey: ['pos-z', session.id] })
      onClose()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Clôture impossible'),
  })

  const ajouterMouvement = useMutation({
    mutationFn: () => apiService.createPosCashMovement(session.id, mouvement),
    onSuccess: () => {
      setMouvement({ kind: 'out', amount: '', reason: '' })
      queryClient.invalidateQueries({ queryKey: ['pos-cash-movements', session.id] })
      queryClient.invalidateQueries({ queryKey: ['pos-z', session.id] })
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || 'Mouvement refusé'),
  })

  if (zQuery.isLoading) return <LoadingSpinner />
  const z = zQuery.data
  const mouvements = mouvementsQuery.data || []

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      {/* Rapport Z */}
      <div className="card">
        <div className="card-content space-y-3">
          <h3 className="font-semibold flex items-center gap-2">
            <Receipt className="h-4 w-4" /> Z — {z.register} · session {z.number}
          </h3>

          <div className="grid grid-cols-2 gap-3 text-sm">
            <Chiffre label="Tickets" valeur={String(z.orders_count)} />
            <Chiffre label="Dont remboursements" valeur={String(z.refunds_count)} />
            <Chiffre label="Total HT" valeur={formatDT(Number(z.sales_ht))} />
            <Chiffre label="TVA" valeur={formatDT(Number(z.tax))} />
            <Chiffre label="Total TTC" valeur={formatDT(Number(z.sales_ttc))} fort />
            <Chiffre label="Remises" valeur={formatDT(Number(z.discount))} />
          </div>

          <div>
            <div className="text-xs text-gray-500 mb-1">Par mode de règlement</div>
            <div className="space-y-1 text-sm">
              {Object.entries(z.by_method || {})
                .filter(([, v]) => Number(v) !== 0)
                .map(([k, v]) => (
                  <div key={k} className="flex justify-between">
                    <span>{LIBELLES_MODES[k] || k}</span>
                    <span>{formatDT(Number(v))}</span>
                  </div>
                ))}
            </div>
          </div>

          {(z.taxes_by_rate || []).length > 0 && (
            <div>
              <div className="text-xs text-gray-500 mb-1">Ventilation TVA</div>
              <table className="w-full text-sm">
                <tbody>
                  {z.taxes_by_rate.map((t: any) => (
                    <tr key={t.rate}>
                      <td>{(Number(t.rate) * 100).toFixed(1)} %</td>
                      <td className="text-right">{formatDT(Number(t.base))}</td>
                      <td className="text-right">{formatDT(Number(t.tax))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {Number(z.invoiced_count) > 0 && (
            <div className="text-xs rounded-lg bg-mist-100 dark:bg-ink-800 p-3">
              {z.invoiced_count} ticket(s) transformé(s) en facture, pour{' '}
              {formatDT(Number(z.invoiced_ttc))}. Ils sont encaissés ici mais
              comptabilisés par leur facture : la recette de la session les exclut
              pour ne pas compter le chiffre d'affaires deux fois.
            </div>
          )}
        </div>
      </div>

      {/* Comptage et mouvements */}
      <div className="space-y-4">
        <div className="card">
          <div className="card-content space-y-3">
            <h3 className="font-semibold flex items-center gap-2">
              <Lock className="h-4 w-4" /> Comptage du tiroir
            </h3>

            {ouverte ? (
              <>
                <p className="text-xs text-gray-500">
                  Comptez le tiroir, puis saisissez ce que vous avez trouvé.
                  L'attendu s'affiche après : le connaître d'avance transformerait
                  le comptage en recopie.
                </p>
                <div>
                  <label className="block text-xs text-gray-500 mb-1">Espèces comptées</label>
                  <input
                    className="input"
                    inputMode="decimal"
                    value={compte}
                    onChange={(e) => setCompte(e.target.value)}
                    placeholder="0.000"
                  />
                </div>
                {compte !== '' && (
                  <div className="rounded-lg bg-mist-100 dark:bg-ink-800 p-3 text-sm space-y-1">
                    <div className="flex justify-between">
                      <span>Attendu</span><span>{formatDT(Number(z.expected_cash))}</span>
                    </div>
                    <div className="flex justify-between font-semibold">
                      <span>Écart</span>
                      <span className={
                        Math.abs(Number(compte) - Number(z.expected_cash)) < 0.0005
                          ? 'text-green-700 dark:text-green-400'
                          : 'text-red-700 dark:text-red-400'
                      }>
                        {formatDT(Number(compte) - Number(z.expected_cash))}
                      </span>
                    </div>
                  </div>
                )}
                <div>
                  <label className="block text-xs text-gray-500 mb-1">
                    Note de clôture
                  </label>
                  <input
                    className="input"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="Explication de l'écart, incident…"
                  />
                </div>
                <Button
                  className="w-full"
                  onClick={() => cloturer.mutate()}
                  disabled={compte === '' || cloturer.isPending}
                >
                  Clôturer la caisse
                </Button>
                <p className="text-xs text-gray-500">
                  L'écart est enregistré tel quel : un manque part en charge, un
                  excédent en produit. Il n'est jamais absorbé dans la recette,
                  sinon le chiffre d'affaires serait faux et le signal perdu.
                </p>
              </>
            ) : (
              <div className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span>Attendu</span><span>{formatDT(Number(session.expected_cash))}</span>
                </div>
                <div className="flex justify-between">
                  <span>Compté</span><span>{formatDT(Number(session.counted_cash))}</span>
                </div>
                <div className="flex justify-between font-semibold">
                  <span>Écart</span>
                  <span className={Number(session.cash_difference) === 0
                    ? 'text-green-700 dark:text-green-400'
                    : 'text-red-700 dark:text-red-400'}>
                    {formatDT(Number(session.cash_difference))}
                  </span>
                </div>
                {session.closing_note && (
                  <p className="text-xs text-gray-500">{session.closing_note}</p>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-content space-y-3">
            <h3 className="font-semibold">Mouvements d'espèces</h3>
            <div className="space-y-1 text-sm">
              {mouvements.map((m: any) => (
                <div key={m.id} className="flex items-center gap-2">
                  {m.kind === 'in'
                    ? <ArrowDownLeft className="h-4 w-4 text-green-600" />
                    : <ArrowUpRight className="h-4 w-4 text-red-600" />}
                  <span className="flex-1">{m.reason}</span>
                  <span>{formatDT(Number(m.amount))}</span>
                  {!m.counterpart_account && (
                    <AlertTriangle
                      className="h-4 w-4 text-amber-500"
                      aria-label="Sans contrepartie comptable"
                    />
                  )}
                </div>
              ))}
              {mouvements.length === 0 && (
                <p className="text-gray-500">Aucun mouvement.</p>
              )}
            </div>

            {ouverte && (
              <div className="flex flex-wrap gap-2 items-end">
                <select
                  className="input w-28"
                  value={mouvement.kind}
                  onChange={(e) => setMouvement({ ...mouvement, kind: e.target.value })}
                >
                  <option value="out">Retrait</option>
                  <option value="in">Apport</option>
                </select>
                <input
                  className="input w-28"
                  inputMode="decimal"
                  placeholder="Montant"
                  value={mouvement.amount}
                  onChange={(e) => setMouvement({ ...mouvement, amount: e.target.value })}
                />
                <input
                  className="input flex-1 min-w-[8rem]"
                  placeholder="Motif"
                  value={mouvement.reason}
                  onChange={(e) => setMouvement({ ...mouvement, reason: e.target.value })}
                />
                <Button
                  variant="secondary"
                  onClick={() => ajouterMouvement.mutate()}
                  disabled={!mouvement.amount || !mouvement.reason}
                >
                  Ajouter
                </Button>
              </div>
            )}

            <p className="text-xs text-gray-500">
              Sans mouvement enregistré, tout retrait du tiroir se lit le soir
              comme une erreur de caissier. Un mouvement sans compte de
              contrepartie compte dans l'attendu mais n'est pas comptabilisé :
              savoir si l'argent est parti en banque ou a payé un achat est une
              décision humaine, que la caisse n'invente pas.
            </p>
          </div>
        </div>
      </div>
    </div>
  )
}

const Chiffre: React.FC<{ label: string; valeur: string; fort?: boolean }> = ({ label, valeur, fort }) => (
  <div>
    <div className="text-xs text-gray-500">{label}</div>
    <div className={fort ? 'text-lg font-bold' : 'font-medium'}>{valeur}</div>
  </div>
)

export default PosSessionsPage
