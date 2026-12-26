import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Download, FileText, Palmtree, Send, Wallet } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDate } from '../../utils/date'

/**
 * Mon espace : le libre-service du salarié.
 *
 * Ce qui se demandait au bureau en passant — une attestation, un bulletin, un
 * changement d'adresse — et dont il ne restait aucune trace. Le RIB en est
 * volontairement absent : c'est le vecteur de fraude classique en paie, et il
 * passe par une demande tracée plutôt que par une saisie directe.
 */

const NATURES = [
  { value: 'work_certificate', label: 'Attestation de travail' },
  { value: 'salary_certificate', label: 'Attestation de salaire' },
  { value: 'advance', label: 'Avance sur salaire' },
  { value: 'bank_details', label: 'Changement de coordonnées bancaires' },
  { value: 'other', label: 'Autre demande' },
]

const MySpacePage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [demande, setDemande] = useState({ kind: 'work_certificate', message: '', amount: '' })
  const [coords, setCoords] = useState({ phone: '', address: '', email: '' })

  const actif = Boolean(currentCompany)

  const profilQuery = useQuery({
    queryKey: ['my-profile', currentCompany?.id],
    queryFn: () => apiService.get('/hr/me/'),
    enabled: actif,
    retry: false,
  })
  const piecesQuery = useQuery({
    queryKey: ['my-documents', currentCompany?.id],
    queryFn: () => apiService.getMyDocuments(),
    enabled: actif,
    retry: false,
  })
  const demandesQuery = useQuery({
    queryKey: ['my-requests', currentCompany?.id],
    queryFn: () => apiService.getMyRequests(),
    enabled: actif,
    retry: false,
  })

  const echec = (e: any) =>
    toast.error(e?.response?.data?.error || "L'envoi a échoué.")

  const envoyer = useMutation({
    mutationFn: () => apiService.createMyRequest({
      kind: demande.kind, message: demande.message,
      amount: demande.amount || null,
    }),
    onSuccess: () => {
      toast.success('Demande envoyée.')
      setDemande({ kind: 'work_certificate', message: '', amount: '' })
      queryClient.invalidateQueries({ queryKey: ['my-requests'] })
    },
    onError: echec,
  })

  const majCoords = useMutation({
    mutationFn: () => apiService.updateMyContactDetails(
      Object.fromEntries(Object.entries(coords).filter(([, v]) => v))),
    onSuccess: () => {
      toast.success('Coordonnées mises à jour.')
      setCoords({ phone: '', address: '', email: '' })
      queryClient.invalidateQueries({ queryKey: ['my-profile'] })
    },
    onError: echec,
  })

  if (profilQuery.isError) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Aucune fiche employé n'est liée à votre compte.
      </div>
    )
  }
  if (profilQuery.isLoading) return <LoadingSpinner />

  const profil: any = profilQuery.data || {}
  const soldes: any[] = profil.balances || []
  const bulletins: any[] = profil.recent_payslips || []
  const pieces: any[] = (piecesQuery.data as any) || []
  const mesDemandes: any[] = (demandesQuery.data as any) || []
  const avance = demande.kind === 'advance'

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Mon espace</h1>
        <p className="text-gray-500 dark:text-gray-400">
          {profil.employee?.full_name} — {profil.employee?.job_title || 'salarié'}
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <div className="card-content">
            <h2 className="mb-3 flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
              <Palmtree className="h-4 w-4 text-brand-600" /> Mes soldes de congé
            </h2>
            {soldes.length === 0 ? (
              <p className="text-sm text-gray-500">Aucun solde à afficher.</p>
            ) : (
              <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
                {soldes.map((s) => (
                  <li key={s.id} className="flex justify-between py-2">
                    <span>{s.leave_type_name}</span>
                    <span className="font-medium tabular-nums">
                      {s.remaining_days} j restants
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-content">
            <h2 className="mb-3 flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
              <Wallet className="h-4 w-4 text-brand-600" /> Mes bulletins
            </h2>
            {bulletins.length === 0 ? (
              <p className="text-sm text-gray-500">Aucun bulletin disponible.</p>
            ) : (
              <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
                {bulletins.map((b) => (
                  <li key={b.id} className="flex items-center justify-between py-2">
                    <span>{b.period_label || `${b.period}`}</span>
                    <a href={apiService.myPayslipPdfUrl(b.id)}
                       target="_blank" rel="noreferrer"
                       className="inline-flex items-center gap-1 text-brand-700 hover:underline">
                      <Download className="h-4 w-4" /> PDF
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-content">
          <h2 className="mb-3 flex items-center gap-2 font-semibold text-gray-900 dark:text-white">
            <FileText className="h-4 w-4 text-brand-600" /> Mes documents
          </h2>
          {pieces.length === 0 ? (
            <p className="text-sm text-gray-500">Aucune pièce partagée avec vous.</p>
          ) : (
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {pieces.map((d) => (
                <li key={d.id} className="flex items-center justify-between py-2">
                  <a href={d.file} target="_blank" rel="noreferrer"
                     className="text-brand-700 hover:underline">{d.title}</a>
                  <span className="text-xs text-gray-400">
                    {d.expiry_date ? `valable jusqu'au ${formatDate(d.expiry_date)}` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-content space-y-4">
          <h2 className="font-semibold text-gray-900 dark:text-white">Mes demandes</h2>

          <div className="flex flex-wrap items-end gap-2">
            <label className="block flex-1 min-w-[200px]">
              <span className="text-xs text-gray-500 dark:text-gray-400">Nature</span>
              <select className="input mt-1" value={demande.kind}
                      onChange={(e) => setDemande({ ...demande, kind: e.target.value })}>
                {NATURES.map((n) => <option key={n.value} value={n.value}>{n.label}</option>)}
              </select>
            </label>
            {avance && (
              <label className="block w-36">
                <span className="text-xs text-gray-500 dark:text-gray-400">Montant (DT)</span>
                <input className="input mt-1" type="number" step="0.001"
                       value={demande.amount}
                       onChange={(e) => setDemande({ ...demande, amount: e.target.value })} />
              </label>
            )}
            <label className="block flex-1 min-w-[200px]">
              <span className="text-xs text-gray-500 dark:text-gray-400">Précisions</span>
              <input className="input mt-1" value={demande.message}
                     onChange={(e) => setDemande({ ...demande, message: e.target.value })} />
            </label>
            <Button loading={envoyer.isPending} onClick={() => envoyer.mutate()}>
              <Send className="h-4 w-4 mr-1" /> Envoyer
            </Button>
          </div>

          {mesDemandes.length > 0 && (
            <ul className="divide-y divide-mist-200 dark:divide-ink-700 text-sm">
              {mesDemandes.map((d) => (
                <li key={d.id} className="flex flex-wrap justify-between gap-2 py-2">
                  <span>
                    {d.kind_display}
                    {d.message && <span className="block text-xs text-gray-500">{d.message}</span>}
                  </span>
                  <span className="text-xs text-gray-500">
                    {d.status_display}
                    {d.decision_note && ` — ${d.decision_note}`}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-content space-y-3">
          <h2 className="font-semibold text-gray-900 dark:text-white">Mes coordonnées</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block">
              <span className="text-xs text-gray-500 dark:text-gray-400">Téléphone</span>
              <input className="input mt-1" placeholder={profil.employee?.phone || '—'}
                     value={coords.phone}
                     onChange={(e) => setCoords({ ...coords, phone: e.target.value })} />
            </label>
            <label className="block">
              <span className="text-xs text-gray-500 dark:text-gray-400">E-mail</span>
              <input className="input mt-1" placeholder={profil.employee?.email || '—'}
                     value={coords.email}
                     onChange={(e) => setCoords({ ...coords, email: e.target.value })} />
            </label>
            <label className="block">
              <span className="text-xs text-gray-500 dark:text-gray-400">Adresse</span>
              <input className="input mt-1" placeholder={profil.employee?.address || '—'}
                     value={coords.address}
                     onChange={(e) => setCoords({ ...coords, address: e.target.value })} />
            </label>
          </div>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Vos coordonnées bancaires ne se modifient pas ici : elles font l'objet
            d'une demande, validée par quelqu'un d'autre. C'est ce qui empêche
            qu'un salaire parte ailleurs.
          </p>
          <Button variant="outline" loading={majCoords.isPending}
                  disabled={!coords.phone && !coords.email && !coords.address}
                  onClick={() => majCoords.mutate()}>
            Mettre à jour
          </Button>
        </div>
      </div>
    </div>
  )
}

export default MySpacePage
