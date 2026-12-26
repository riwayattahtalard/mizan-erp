import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router-dom'
import { Plus, Edit, Trash2, Eye, Users, Building2, User as UserRound } from 'lucide-react'
import { toast } from 'react-hot-toast'
import { useServerSort, SortHead } from '../../../components/ui/SortHead'

import { Contact, contactStatusBadge } from '../../../types/contact'
import { contactSection } from '../section'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import PageTabs from '../../../components/navigation/PageTabs'

const ContactsList: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState('')
  // Rôle (client / fournisseur) et nature (personne morale / physique) : un
  // même tiers peut être client ET fournisseur, d'où deux cases distinctes.
  const [roleFilter, setRoleFilter] = useState<'' | 'customer' | 'supplier'>('')
  const [natureFilter, setNatureFilter] = useState<'' | 'company' | 'individual'>('')

  // Débounce de la recherche : on ne relance la requête que 300ms après la
  // dernière frappe (et on revient à la page 1). Évite de recharger la liste —
  // et donc de faire perdre le focus à l'input — à chaque lettre tapée.
  useEffect(() => {
    const handle = setTimeout(() => {
      setDebouncedSearch(searchTerm.trim())
      setCurrentPage(1)
    }, 300)
    return () => clearTimeout(handle)
  }, [searchTerm])

  // Le même composant sert /contacts et /entreprises : deux vues d'une même
  // donnée. Le menu ouvre sur /entreprises, filtré sur les personnes morales ;
  // /contacts n'est pas filtré et montre tout le portefeuille, les onglets
  // ci-dessous permettant de passer de l'un à l'autre. Auparavant, /contacts
  // n'affichait que les personnes physiques et rien ne le disait.
  const location = useLocation()
  const { section, basePath } = contactSection(location.pathname)
  const isCompany = section === 'company'
  const isIndividual = section === 'individual'
  const filtreSociete = isCompany ? true : isIndividual ? false
    : natureFilter === 'company' ? true : natureFilter === 'individual' ? false : undefined
  const filtreRole = {
    is_customer: roleFilter === 'customer' ? true : undefined,
    is_supplier: roleFilter === 'supplier' ? true : undefined,
  }

  // Les entreprises d'abord : c'est le client type, et c'est là que le menu
  // ouvre. « Contacts » reste tout le portefeuille, entreprises comprises.
  const ONGLETS = [
    { label: 'Entreprises', href: '/entreprises' },
    { label: 'Particuliers', href: '/particuliers' },
    { label: 'Contacts', href: '/contacts' },
  ]

  const pageSize = 20
  const { ordering, toggle } = useServerSort('name')
  const onSort = (f: string) => { toggle(f); setCurrentPage(1) }
  const { data, isLoading, error } = useQuery({
    queryKey: ['contacts', {
      search: debouncedSearch,
      page: currentPage,
      page_size: pageSize,
      status: statusFilter,
      is_company: filtreSociete,
      ...filtreRole,
      ordering,
    }],
    queryFn: () => apiService.getContacts({
      search: debouncedSearch || undefined,
      page: currentPage,
      page_size: pageSize,
      status: statusFilter || undefined,
      is_company: filtreSociete,
      ...filtreRole,
      ordering,
    }),
    // Garde la liste précédente affichée pendant le rechargement -> pas d'écran
    // de chargement plein page qui démonterait la barre de recherche.
    placeholderData: keepPreviousData,
  })

  const contacts = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / pageSize)

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteContact(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['contacts'] })
      toast.success(t('contacts.messages.deleteSuccess'))
    },
    onError: (error: any) => {
      console.error('Error deleting contact:', error)
      toast.error(error.response?.data?.message || t('contacts.errors.deleteFailed'))
    }
  })

  const handleDelete = (contact: Contact) => {
    if (window.confirm(t('contacts.confirmDelete', { name: contact.display_name }))) {
      deleteMutation.mutate(contact.id)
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
          {isCompany ? <Building2 className="h-8 w-8 text-brand-600" /> : isIndividual ? <UserRound className="h-8 w-8 text-brand-600" /> : <Users className="h-8 w-8 text-brand-600" />}
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{isCompany ? 'Entreprises' : isIndividual ? 'Particuliers' : t('contacts.title')}</h1>
            <p className="text-gray-600 dark:text-gray-400">
              {isCompany ? `${data?.count || 0} entreprise(s)` : isIndividual ? `${data?.count || 0} particulier(s)` : t('contacts.subtitle', { count: data?.count || 0 })}
            </p>
          </div>
        </div>
        <Link to={`${basePath}/new`}>
          <Button variant="primary">
            <Plus className="h-4 w-4 mr-2" />
            {isCompany ? 'Nouvelle entreprise' : isIndividual ? 'Nouveau particulier' : t('contacts.actions.create')}
          </Button>
        </Link>
      </div>

      {/* Filters */}
      <div className="flex items-center space-x-4">
        <div className="flex-1 max-w-md">
          <Input
            type="text"
            placeholder={t('contacts.search.placeholder')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
          />
        </div>
        
        <select
          value={statusFilter}
          onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1) }}
          className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
        >
          <option value="">{t('contacts.filters.allStatuses')}</option>
          <option value="customer">{t('contacts.status.customer')}</option>
          <option value="occasional">{t('contacts.status.occasional')}</option>
          <option value="terminated">{t('contacts.status.terminated')}</option>
          <option value="inactive">{t('contacts.status.inactive')}</option>
        </select>

        <select
          value={roleFilter}
          onChange={(e) => { setRoleFilter(e.target.value as typeof roleFilter); setCurrentPage(1) }}
          className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
        >
          <option value="">{t('contacts.filters.allRoles')}</option>
          <option value="customer">{t('contacts.filters.customers')}</option>
          <option value="supplier">{t('contacts.filters.suppliers')}</option>
        </select>

        {section === 'all' && (
          <select
            value={natureFilter}
            onChange={(e) => { setNatureFilter(e.target.value as typeof natureFilter); setCurrentPage(1) }}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
          >
            <option value="">{t('contacts.filters.allNatures')}</option>
            <option value="company">{t('contacts.filters.companies')}</option>
            <option value="individual">{t('contacts.filters.individuals')}</option>
          </select>
        )}
        
      </div>

      {/* Contacts Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="table-header">
              <tr>
                <SortHead field="name" ordering={ordering} onSort={onSort}>{t('contacts.fields.name')}</SortHead>
                <SortHead field="is_company" ordering={ordering} onSort={onSort}>{t('contacts.fields.type')}</SortHead>
                <SortHead field="email" ordering={ordering} onSort={onSort}>{t('contacts.fields.email')}</SortHead>
                <SortHead field="phone" ordering={ordering} onSort={onSort}>{t('contacts.fields.phone')}</SortHead>
                <SortHead field="status" ordering={ordering} onSort={onSort}>{t('contacts.fields.status')}</SortHead>
                <th className="table-head">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {contacts.map((contact: Contact) => (
                <tr key={contact.id} className="table-row">
                  <td className="table-cell">
                    <div className="flex items-center space-x-3">
                      {contact.is_company ? (
                        <Building2 className="h-5 w-5 text-gray-400" />
                      ) : (
                        <Users className="h-5 w-5 text-gray-400" />
                      )}
                      <div>
                        <div className="font-medium text-gray-900 dark:text-white">
                          {contact.display_name}
                        </div>
                        {contact.is_company && contact.contact_person_name && (
                          <div className="text-sm text-gray-500 dark:text-gray-400">
                            {t('contacts.contactPerson')}: {contact.contact_person_name}
                          </div>
                        )}
                      </div>
                    </div>
                  </td>
                  <td className="table-cell">
                    <div className="flex flex-wrap gap-1">
                      <span className="inline-flex px-2 py-1 text-xs font-semibold rounded-full bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-250">
                        {contact.is_company ? t('contacts.types.company') : t('contacts.types.individual')}
                      </span>
                      {contact.is_customer && (
                        <span className="inline-flex px-2 py-1 text-xs font-semibold rounded-full bg-brand-100 text-brand-800 dark:bg-brand-900/40 dark:text-brand-300">
                          {t('contacts.roles.customer')}
                        </span>
                      )}
                      {contact.is_supplier && (
                        <span className="inline-flex px-2 py-1 text-xs font-semibold rounded-full bg-indigo-100 text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-300">
                          {t('contacts.roles.supplier')}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="table-cell">
                    {contact.email && (
                      <a href={`mailto:${contact.email}`} className="text-brand-600 dark:text-brand-400 hover:text-brand-700">
                        {contact.email}
                      </a>
                    )}
                  </td>
                  <td className="table-cell">
                    {contact.phone && (
                      <a href={`tel:${contact.phone}`} className="text-brand-600 dark:text-brand-400 hover:text-brand-700">
                        {contact.phone}
                      </a>
                    )}
                  </td>
                  <td className="table-cell">
                    <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${contactStatusBadge(contact.status)}`}>
                      {t(`contacts.status.${contact.status}`)}
                    </span>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-2">
                      <Link to={`${basePath}/${contact.id}`}>
                        <Button variant="outline" size="sm" title={t('common.view')}>
                          <Eye className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Link to={`${basePath}/${contact.id}/edit`}>
                        <Button variant="outline" size="sm" title={t('common.edit')}>
                          <Edit className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Button 
                        variant="outline" 
                        size="sm" 
                        onClick={() => handleDelete(contact)}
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

export default ContactsList
