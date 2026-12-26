import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, Edit, Trash2, Eye, MapPin, Building } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { useServerSort, SortHead } from '../../../components/ui/SortHead'
import { Site } from '../../../types/site'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import PageTabs from '../../../components/navigation/PageTabs'

/**
 * Contact affiché pour un site : l'interlocuteur saisi sur le site, sinon le
 * premier contact rattaché. L'API ne renvoie pas de champ `contact_name`.
 */
const contactNameOf = (site: Site): string =>
  site.contact_person || site.contacts_details?.[0]?.display_name || ''

const ONGLETS = [{ label: 'Liste des sites', href: '/sites' }, { label: 'Carte & tournées', href: '/carte' }]

const SitesList: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState('')
  const [typeFilter, setTypeFilter] = useState('')

  // Débounce de la recherche (évite le rechargement/perte de focus à chaque frappe).
  useEffect(() => {
    const h = setTimeout(() => { setDebouncedSearch(searchTerm.trim()); setCurrentPage(1) }, 300)
    return () => clearTimeout(h)
  }, [searchTerm])

  const pageSize = 20
  const { ordering, toggle } = useServerSort('code')
  const onSort = (f: string) => { toggle(f); setCurrentPage(1) }
  const { data, isLoading, error } = useQuery({
    queryKey: ['sites', {
      search: debouncedSearch,
      page: currentPage,
      page_size: pageSize,
      status: statusFilter,
      site_type: typeFilter,
      ordering
    }],
    queryFn: () => apiService.getSites({
      search: debouncedSearch || undefined,
      page: currentPage,
      page_size: pageSize,
      status: statusFilter || undefined,
      site_type: typeFilter || undefined,
      ordering
    }),
    placeholderData: keepPreviousData,
  })

  const sites = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / pageSize)

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteSite(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sites'] })
      toast.success(t('sites.messages.deleteSuccess'))
    },
    onError: (error: any) => {
      console.error('Error deleting site:', error)
      toast.error(error.response?.data?.message || t('sites.errors.deleteFailed'))
    }
  })

  const handleDelete = (site: Site) => {
    if (window.confirm(t('sites.confirmDelete', { name: site.designation }))) {
      deleteMutation.mutate(site.id)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600">{t('errors.generic')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageTabs tabs={ONGLETS} />
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <MapPin className="h-8 w-8 text-brand-600" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('sites.title')}</h1>
            <p className="text-gray-600 dark:text-gray-400">
              {t('sites.subtitle', { count: data?.count || 0 })}
            </p>
          </div>
        </div>
        <Link to="/sites/new">
          <Button variant="primary">
            <Plus className="h-4 w-4 mr-2" />
            {t('sites.actions.create')}
          </Button>
        </Link>
      </div>

      {/* Filters */}
      <div className="flex items-center space-x-4">
        <div className="flex-1 max-w-md">
          <Input
            type="text"
            placeholder={t('sites.search.placeholder')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
          />
        </div>
        
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
        >
          <option value="">{t('sites.filters.allStatuses')}</option>
          <option value="active">{t('sites.status.active')}</option>
          <option value="inactive">{t('sites.status.inactive')}</option>
          <option value="maintenance">{t('sites.status.maintenance')}</option>
          <option value="closed">{t('sites.status.closed')}</option>
        </select>
        
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
        >
          <option value="">{t('sites.filters.allTypes')}</option>
          <option value="office">{t('sites.types.office')}</option>
          <option value="warehouse">{t('sites.types.warehouse')}</option>
          <option value="factory">{t('sites.types.factory')}</option>
          <option value="store">{t('sites.types.store')}</option>
          <option value="other">{t('sites.types.other')}</option>
        </select>
      </div>

      {/* Sites Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="table-header">
              <tr>
                <SortHead field="code" ordering={ordering} onSort={onSort}>{t('sites.fields.code')}</SortHead>
                <SortHead field="designation" ordering={ordering} onSort={onSort}>{t('sites.fields.designation')}</SortHead>
                <th className="table-head">{t('sites.fields.contact')}</th>
                <SortHead field="site_type" ordering={ordering} onSort={onSort}>{t('sites.fields.type')}</SortHead>
                <SortHead field="city" ordering={ordering} onSort={onSort}>{t('sites.fields.address')}</SortHead>
                <th className="table-head">{t('sites.fields.status')}</th>
                <th className="table-head">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {sites.map((site: Site) => (
                <tr key={site.id} className="table-row">
                  <td className="table-cell">
                    <div className="font-medium text-gray-900 dark:text-white">{site.code}</div>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-3">
                      <Building className="h-5 w-5 text-gray-400" />
                      <div>
                        <div className="font-medium text-gray-900 dark:text-white">{site.designation}</div>
                        {site.description && (
                          <div className="text-sm text-gray-500 dark:text-gray-400">{site.description}</div>
                        )}
                      </div>
                    </div>
                  </td>
                  <td className="table-cell">
                    {contactNameOf(site) && (
                      <div className="text-gray-900 dark:text-gray-100">{contactNameOf(site)}</div>
                    )}
                  </td>
                  <td className="table-cell">
                    <span className="inline-flex px-2 py-1 text-xs font-semibold rounded-full bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-250">
                      {t(`sites.types.${site.site_type}`)}
                    </span>
                  </td>
                  <td className="table-cell">
                    {site.full_address && (
                      <div className="text-gray-900 dark:text-gray-100 max-w-xs truncate" title={site.full_address}>
                        {site.full_address}
                      </div>
                    )}
                  </td>
                  <td className="table-cell">
                    <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${
                      site.status === 'active' ? 'bg-green-100 text-green-800 dark:bg-green-900/35 dark:text-green-300' :
                      site.status === 'inactive' ? 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300' :
                      site.status === 'maintenance' ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/35 dark:text-yellow-300' :
                      'bg-red-100 text-red-800 dark:bg-red-900/35 dark:text-red-300'
                    }`}>
                      {t(`sites.status.${site.status}`)}
                    </span>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-2">
                      <Link to={`/sites/${site.id}`}>
                        <Button variant="outline" size="sm" title={t('common.view')}>
                          <Eye className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Link to={`/sites/${site.id}/edit`}>
                        <Button variant="outline" size="sm" title={t('common.edit')}>
                          <Edit className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Button 
                        variant="outline" 
                        size="sm" 
                        onClick={() => handleDelete(site)}
                        disabled={deleteMutation.isPending}
                        title={t('common.delete')}
                        className="text-red-600 hover:text-red-700"
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between px-6 py-4 border-t border-gray-200 dark:border-gray-750">
            <div className="text-sm text-gray-700 dark:text-gray-300">
              {t('common.pagination.showing', {
                start: ((currentPage - 1) * pageSize) + 1,
                end: Math.min(currentPage * pageSize, data?.count || 0),
                total: data?.count || 0
              })}
            </div>
            <div className="flex items-center space-x-2">
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage === 1}
                onClick={() => setCurrentPage(currentPage - 1)}
              >
                {t('common.previous')}
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage === totalPages}
                onClick={() => setCurrentPage(currentPage + 1)}
              >
                {t('common.next')}
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default SitesList
