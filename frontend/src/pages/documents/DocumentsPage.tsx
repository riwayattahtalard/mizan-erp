import React, { useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  AlertTriangle, Download, FolderPlus, History, Lock,
  Search, Trash2, Unlock, Upload,
} from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDateTime } from '../../utils/date'

/**
 * GED centrale : chercher une pièce sans savoir où elle a été déposée.
 *
 * L'écran répond à la question qu'on se pose vraiment — « où est le contrat
 * signé avec Telecom ? » — là où les fiches répondent à l'autre, « quels
 * documents porte ce client ». Les deux vues coexistent : le classement en
 * dossiers est un complément, jamais un remplacement du rattachement d'origine.
 */

interface Dossier {
  id: number
  name: string
  parent: number | null
  full_path: string
  document_count: number
}

interface Piece {
  id: number
  title: string
  document_type: string
  file: string
  file_size: number
  folder: number | null
  folder_path: string
  owner_label: string
  owner_type: string
  uploaded_by_name: string
  is_confidential: boolean
  expiry_date: string | null
  is_expired: boolean
  is_retained: boolean
  legal_hold: boolean
  retention_until: string | null
  version_number: number
  version_count: number
  created_at: string
}

const FILTRES = [
  { cle: '', label: 'Toutes' },
  { cle: 'expiring', label: 'Bientôt périmées' },
  { cle: 'expired', label: 'Périmées' },
  { cle: 'retained', label: 'À conserver' },
]

const poids = (octets: number) =>
  octets > 1048576 ? `${(octets / 1048576).toFixed(1)} Mo`
    : octets > 1024 ? `${Math.round(octets / 1024)} Ko` : `${octets} o`

const DocumentsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [recherche, setRecherche] = useState('')
  const [etat, setEtat] = useState('')
  const [dossier, setDossier] = useState<number | null>(null)
  const [nouveauDossier, setNouveauDossier] = useState('')
  const [versionsDe, setVersionsDe] = useState<number | null>(null)
  const fichierRef = useRef<HTMLInputElement>(null)
  const [ciblePourVersion, setCible] = useState<number | null>(null)

  const actif = Boolean(currentCompany)

  const dossiersQuery = useQuery<Dossier[]>({
    queryKey: ['document-folders', currentCompany?.id],
    queryFn: () => apiService.getDocumentFolders(),
    enabled: actif,
  })
  const piecesQuery = useQuery<Piece[]>({
    queryKey: ['documents', currentCompany?.id, recherche, etat, dossier],
    queryFn: () => apiService.getDocuments({
      search: recherche || undefined,
      state: etat || undefined,
      folder: dossier ?? undefined,
    }),
    enabled: actif,
  })
  const statsQuery = useQuery({
    queryKey: ['document-stats', currentCompany?.id],
    queryFn: () => apiService.getDocumentStats(),
    enabled: actif,
  })
  const versionsQuery = useQuery({
    queryKey: ['document-versions', versionsDe],
    queryFn: () => apiService.getDocumentVersions(versionsDe as number),
    enabled: Boolean(versionsDe),
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['documents'] })
    queryClient.invalidateQueries({ queryKey: ['document-folders'] })
    queryClient.invalidateQueries({ queryKey: ['document-stats'] })
  }
  const echec = (e: any) =>
    toast.error(e?.response?.data?.error || e?.response?.data?.detail
      || 'Opération refusée.')

  const creerDossier = useMutation({
    mutationFn: () => apiService.createDocumentFolder({
      name: nouveauDossier.trim(), parent: dossier }),
    onSuccess: () => { setNouveauDossier(''); rafraichir() },
    onError: echec,
  })
  const ranger = useMutation({
    mutationFn: ({ id, folder }: { id: number; folder: number | null }) =>
      apiService.moveDocument(id, folder),
    onSuccess: rafraichir,
    onError: echec,
  })
  const geler = useMutation({
    mutationFn: ({ id, hold }: { id: number; hold: boolean }) =>
      apiService.holdDocument(id, hold),
    onSuccess: () => { toast.success('Gel mis à jour.'); rafraichir() },
    onError: echec,
  })
  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteDocument(id),
    onSuccess: () => { toast.success('Pièce supprimée.'); rafraichir() },
    onError: echec,
  })
  const nouvelleVersion = useMutation({
    mutationFn: ({ id, file }: { id: number; file: File }) =>
      apiService.uploadDocumentVersion(id, file),
    onSuccess: () => { toast.success('Nouvelle version déposée.'); rafraichir() },
    onError: echec,
  })

  const pieces = useMemo(() => piecesQuery.data || [], [piecesQuery.data])
  const dossiers = dossiersQuery.data || []
  const stats: any = statsQuery.data || {}

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour consulter ses documents.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Documents</h1>
        <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
          Toutes les pièces de la société, quelle que soit la fiche sur laquelle
          elles ont été déposées.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        {[
          { label: 'Pièces', valeur: stats.total ?? '—' },
          { label: 'Périmées', valeur: stats.expired ?? '—', alerte: (stats.expired ?? 0) > 0 },
          { label: 'Bientôt périmées', valeur: stats.expiring ?? '—' },
          { label: 'Non classées', valeur: stats.unfiled ?? '—' },
        ].map((carte) => (
          <div key={carte.label} className="card">
            <div className="card-content py-4">
              <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                {carte.label}
              </p>
              <p className={`text-2xl font-semibold tabular-nums ${
                carte.alerte ? 'text-red-600' : 'text-gray-900 dark:text-white'}`}>
                {carte.valeur}
              </p>
            </div>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            className="input pl-9" placeholder="Titre, description, numéro de pièce…"
            value={recherche} onChange={(e) => setRecherche(e.target.value)}
          />
        </div>
        <select className="input w-auto" value={etat} onChange={(e) => setEtat(e.target.value)}>
          {FILTRES.map((f) => <option key={f.cle} value={f.cle}>{f.label}</option>)}
        </select>
        <select
          className="input w-auto" value={dossier ?? ''}
          onChange={(e) => setDossier(e.target.value ? Number(e.target.value) : null)}
        >
          <option value="">Tous les dossiers</option>
          {dossiers.map((d) => (
            <option key={d.id} value={d.id}>{d.full_path} ({d.document_count})</option>
          ))}
        </select>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          className="input w-auto flex-1 min-w-[180px]"
          placeholder={dossier ? 'Sous-dossier…' : 'Nouveau dossier…'}
          value={nouveauDossier} onChange={(e) => setNouveauDossier(e.target.value)}
        />
        <Button
          variant="outline" loading={creerDossier.isPending}
          disabled={!nouveauDossier.trim()}
          onClick={() => creerDossier.mutate()}
        >
          <FolderPlus className="h-4 w-4 mr-1" /> Créer le dossier
        </Button>
      </div>

      {piecesQuery.isLoading ? <LoadingSpinner /> : pieces.length === 0 ? (
        <div className="card">
          <div className="card-content text-center py-12 text-gray-500 dark:text-gray-400">
            Aucune pièce ne correspond. Les documents se déposent depuis les
            fiches — un contrat sur un client, une attestation sur un site — et
            se retrouvent tous ici.
          </div>
        </div>
      ) : (
        <div className="card">
          <div className="card-content p-0 divide-y divide-mist-200 dark:divide-ink-700">
            {pieces.map((piece) => (
              <div key={piece.id} className="p-4 space-y-2">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium text-gray-900 dark:text-white">
                      {piece.title}
                      {piece.version_number > 1 && (
                        <span className="ml-2 text-xs font-normal text-gray-500">
                          v{piece.version_number}
                        </span>
                      )}
                      {piece.legal_hold && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-amber-100 dark:bg-amber-900/30 px-2 py-0.5 text-xs text-amber-800 dark:text-amber-300">
                          <Lock className="h-3 w-3" /> gelée
                        </span>
                      )}
                      {piece.is_expired && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-red-100 dark:bg-red-900/30 px-2 py-0.5 text-xs text-red-800 dark:text-red-300">
                          <AlertTriangle className="h-3 w-3" /> périmée
                        </span>
                      )}
                    </p>
                    <p className="text-sm text-gray-500 dark:text-gray-400">
                      {piece.owner_label && `${piece.owner_label} · `}
                      {piece.folder_path || 'non classée'}
                      {` · ${poids(piece.file_size)}`}
                      {piece.uploaded_by_name && ` · ${piece.uploaded_by_name}`}
                      {` · ${formatDateTime(piece.created_at)}`}
                      {piece.retention_until && ` · à conserver jusqu'au ${piece.retention_until}`}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-wrap gap-1">
                    {piece.file && (
                      <a href={piece.file} target="_blank" rel="noreferrer"
                         className="btn btn-outline h-8 px-3 text-xs">
                        <Download className="h-3.5 w-3.5" />
                      </a>
                    )}
                    <select
                      className="input h-8 w-auto py-0 text-xs"
                      value={piece.folder ?? ''}
                      onChange={(e) => ranger.mutate({
                        id: piece.id,
                        folder: e.target.value ? Number(e.target.value) : null,
                      })}
                    >
                      <option value="">Non classée</option>
                      {dossiers.map((d) => (
                        <option key={d.id} value={d.id}>{d.full_path}</option>
                      ))}
                    </select>
                    <Button
                      variant="outline" size="sm" title="Déposer une nouvelle version"
                      onClick={() => { setCible(piece.id); fichierRef.current?.click() }}
                    >
                      <Upload className="h-3.5 w-3.5" />
                    </Button>
                    {piece.version_count > 0 && (
                      <Button
                        variant="ghost" size="sm" title="Versions précédentes"
                        onClick={() => setVersionsDe(versionsDe === piece.id ? null : piece.id)}
                      >
                        <History className="h-3.5 w-3.5" />
                      </Button>
                    )}
                    <Button
                      variant="ghost" size="sm"
                      title={piece.legal_hold ? 'Lever le gel probatoire' : 'Geler (litige ou contrôle)'}
                      onClick={() => geler.mutate({ id: piece.id, hold: !piece.legal_hold })}
                    >
                      {piece.legal_hold
                        ? <Unlock className="h-3.5 w-3.5" />
                        : <Lock className="h-3.5 w-3.5" />}
                    </Button>
                    <Button
                      variant="ghost" size="sm" aria-label={`Supprimer ${piece.title}`}
                      disabled={piece.is_retained}
                      title={piece.is_retained
                        ? 'Pièce sous obligation de conservation'
                        : 'Supprimer'}
                      onClick={() => {
                        if (window.confirm(`Supprimer « ${piece.title} » ?`)) {
                          supprimer.mutate(piece.id)
                        }
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>

                {versionsDe === piece.id && (
                  <ul className="ml-4 space-y-1 border-l-2 border-mist-200 dark:border-ink-700 pl-4">
                    {(versionsQuery.data || []).map((v: any) => (
                      <li key={v.id} className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300">
                        <a href={v.file} target="_blank" rel="noreferrer"
                           className="text-brand-700 dark:text-brand-400 hover:underline">
                          v{v.version_number}
                        </a>
                        <span className="text-gray-400">
                          {formatDateTime(v.created_at)}
                          {v.uploaded_by_name && ` · ${v.uploaded_by_name}`}
                          {v.note && ` · ${v.note}`}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <input
        ref={fichierRef} type="file" className="hidden"
        onChange={(e) => {
          const fichier = e.target.files?.[0]
          if (fichier && ciblePourVersion) {
            nouvelleVersion.mutate({ id: ciblePourVersion, file: fichier })
          }
          e.target.value = ''
          setCible(null)
        }}
      />
    </div>
  )
}

export default DocumentsPage
