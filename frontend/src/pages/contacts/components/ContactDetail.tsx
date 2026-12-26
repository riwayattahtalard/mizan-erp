import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, Link, useNavigate, useLocation } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { 
  ArrowLeft, Edit, Trash2, Phone, Mail, Globe, MapPin, 
  Building2, Users, FileText, ExternalLink, Plus, X
, Globe2, Hash } from 'lucide-react'

import { apiService } from '../../../services/api'
import { useAppSelector } from '../../../store'
import { hasModule } from '../../../config/modules'
import { formatDT } from '../../../utils/currency'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import ContactDocuments from './ContactDocuments'
import CommentThread from '../../../components/comments/CommentThread'
import ContactQrCode from './ContactQrCode'
import { formatDate } from '../../../utils/date'
import { contactStatusBadge } from '../../../types/contact'
import { contactSection } from '../section'
import { CONTRACT_STATUSES } from '../../contracts/ContractsPage'

const ContactDetail: React.FC = () => {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { basePath } = contactSection(useLocation().pathname)
  const [showSiteLinkModal, setShowSiteLinkModal] = useState(false)
  // La fiche se lit depuis Contacts comme depuis Entreprises ; ses blocs
  // relevant d'une autre section (relevé et portail : facturation ; pipeline :
  // CRM ; rattachement de sites : Sites) ne s'affichent qu'à qui l'a.
  const user = useAppSelector((state) => state.auth.user)
  const canBilling = hasModule(user as any, 'billing')
  const canCrm = hasModule(user as any, 'crm')
  const canSites = hasModule(user as any, 'sites')

  const { data: contact, isLoading, error } = useQuery({
    queryKey: ['contact', id],
    queryFn: () => apiService.getContact(Number(id)),
    enabled: Boolean(id),
  })

  // Historique commercial du client (opportunités CRM + devis récents).
  const { data: crmSummary } = useQuery({
    queryKey: ['crm-contact-summary', id],
    queryFn: () => apiService.getCrmContactSummary(Number(id)),
    enabled: Boolean(id) && canCrm,
    retry: false, // module CRM éventuellement non autorisé pour cet utilisateur
  })

  // Get sites for this contact
  const { data: contactSites, isLoading: sitesLoading } = useQuery({
    queryKey: ['sites', 'contact', id],
    queryFn: () => apiService.getSites({ contact: id }),
    enabled: Boolean(id),
  })

  // Contrats du client. Un compte sans le droit « gérer les contrats » reçoit
  // un 403 : la section est alors simplement masquée.
  const { data: contractsData, isError: contractsDenied } = useQuery<any>({
    queryKey: ['contracts', 'contact', id],
    queryFn: () => apiService.getContracts({ contact: id, page_size: 50 }),
    enabled: Boolean(id),
    retry: false,
  })
  const contracts: any[] = contractsData?.results || contractsData || []

  // Get all available sites for linking (not already linked to this contact)
  const { data: availableSites } = useQuery({
    queryKey: ['sites', 'available', id],
    queryFn: () => apiService.getSites(),
    enabled: Boolean(id) && showSiteLinkModal,
    select: (data) => {
      const linkedSiteIds = contactSites?.results?.map((site: any) => site.id) || []
      return data?.results?.filter((site: any) => !linkedSiteIds.includes(site.id)) || []
    }
  })

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: () => apiService.deleteContact(Number(id)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['contacts'] })
      toast.success(t('contacts.messages.deleteSuccess'))
      navigate(basePath)
    },
    onError: (error: any) => {
      console.error('Error deleting contact:', error)
      toast.error(error.response?.data?.message || t('contacts.errors.deleteFailed'))
    }
  })

  // Link site to contact mutation
  const linkSiteMutation = useMutation({
    mutationFn: async (siteId: number) => {
      // Get current site data to add the contact to existing contacts array
      const site = await apiService.getSite(siteId)
      const currentContacts = site.contacts || []
      const contactId = Number(id)
      
      // Add contact if not already in the array
      if (!currentContacts.includes(contactId)) {
        const updatedContacts = [...currentContacts, contactId]
        return apiService.updateSite(siteId, { contacts: updatedContacts })
      }
      return site
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sites', 'contact', id] })
      queryClient.invalidateQueries({ queryKey: ['contact', id] })
      queryClient.invalidateQueries({ queryKey: ['sites', 'available', id] })
      toast.success(t('contacts.messages.siteLinkSuccess'))
    },
    onError: (error: any) => {
      toast.error(error.response?.data?.message || t('contacts.errors.siteLinkFailed'))
    }
  })

  // Unlink site from contact mutation  
  const unlinkSiteMutation = useMutation({
    mutationFn: async (siteId: number) => {
      // Get current site data to remove the contact from contacts array
      const site = await apiService.getSite(siteId)
      const currentContacts = site.contacts || []
      const contactId = Number(id)
      
      // Remove contact from the array
      const updatedContacts = currentContacts.filter((cId: number) => cId !== contactId)
      return apiService.updateSite(siteId, { contacts: updatedContacts })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sites', 'contact', id] })
      queryClient.invalidateQueries({ queryKey: ['contact', id] })
      toast.success(t('contacts.messages.siteUnlinkSuccess'))
    },
    onError: (error: any) => {
      toast.error(error.response?.data?.message || t('contacts.errors.siteUnlinkFailed'))
    }
  })

  const handleDelete = () => {
    if (contact && window.confirm(t('contacts.confirmDelete', { name: contact.display_name }))) {
      deleteMutation.mutate()
    }
  }

  const handleLinkSite = (siteId: number) => {
    linkSiteMutation.mutate(siteId)
  }

  const handleUnlinkSite = (siteId: number, siteName: string) => {
    if (window.confirm(t('contacts.confirmSiteUnlink', { siteName }))) {
      unlinkSiteMutation.mutate(siteId)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error || !contact) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600">{t('contacts.errors.notFound')}</p>
        <Link to={basePath}>
          <Button variant="outline" className="mt-4">
            {t('common.back')}
          </Button>
        </Link>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-4">
          <Button
            variant="outline"
            onClick={() => navigate(basePath)}
            className="flex items-center"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            {t('common.back')}
          </Button>
          <div className="flex items-center space-x-3">
            {contact.is_company ? (
              <Building2 className="h-8 w-8 text-brand-600" />
            ) : (
              <Users className="h-8 w-8 text-brand-600" />
            )}
            <div>
              <h1 className="text-2xl font-bold text-gray-900">{contact.display_name}</h1>
              {contact.is_company && contact.contact_person_name && (
                <p className="text-gray-600">
                  {t('contacts.contactPerson')}: {contact.contact_person_name}
                  {contact.contact_person_title && ` - ${contact.contact_person_title}`}
                </p>
              )}
            </div>
          </div>
        </div>
        
        <div className="flex items-center space-x-2">
          {contact.is_customer && canBilling && (
            <Button
              variant="outline"
              onClick={async () => {
                try {
                  await apiService.downloadClientStatement(contact.id, contact.name)
                } catch {
                  toast.error(t('errors.generic'))
                }
              }}
              title={t('contacts.statement.tooltip', 'Télécharger le relevé de compte (PDF)')}
            >
              <FileText className="h-4 w-4 mr-2" />
              {t('contacts.statement.button', 'Relevé')}
            </Button>
          )}
          {canBilling && (
          <Button
            variant="outline"
            onClick={async () => {
              try {
                const res = await apiService.generatePortalLink(contact.id)
                const url = `${window.location.origin}${res.path}`
                await navigator.clipboard.writeText(url)
                toast.success(t('contacts.portal.copied'))
              } catch {
                toast.error(t('errors.generic'))
              }
            }}
            title={t('contacts.portal.tooltip')}
          >
            <Globe2 className="h-4 w-4 mr-2" />
            {t('contacts.portal.button')}
          </Button>
          )}
          {canBilling && (
            <Link to={`/billing/invoices/new?contact=${contact.id}`}>
              <Button variant="outline">
                <FileText className="h-4 w-4 mr-2" />
                Nouvelle facture
              </Button>
            </Link>
          )}
          <Link to={`${basePath}/${contact.id}/edit`}>
            <Button variant="outline">
              <Edit className="h-4 w-4 mr-2" />
              {t('common.edit')}
            </Button>
          </Link>
          <Button 
            variant="outline" 
            onClick={handleDelete}
            disabled={deleteMutation.isPending}
            className="text-red-600 hover:text-red-700"
          >
            <Trash2 className="h-4 w-4 mr-2" />
            {t('common.delete')}
          </Button>
        </div>
      </div>

      {/* Status Badges */}
      <div className="flex items-center space-x-4">
        <span className={`inline-flex px-3 py-1 text-sm font-semibold rounded-full ${contactStatusBadge(contact.status)}`}>
          {t(`contacts.status.${contact.status}`)}
        </span>
        
        <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-gray-100 text-gray-800">
          {contact.is_company ? t('contacts.types.company') : t('contacts.types.individual')}
        </span>
        
        {contact.is_customer && (
          <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-brand-100 text-brand-800">
            {t('contacts.classification.customer')}
          </span>
        )}
        
        {contact.is_supplier && (
          <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-purple-100 text-purple-800">
            {t('contacts.classification.supplier')}
          </span>
        )}
        
        {contact.is_partner && (
          <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-orange-100 text-orange-800">
            {t('contacts.classification.partner')}
          </span>
        )}
      </div>

      {/* Contact Information Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Contact Details */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.contactInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            {contact.customer_code && (
              <div className="flex items-center space-x-3">
                <Hash className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('contacts.fields.customerCode')}
                  </label>
                  <span className="font-mono text-gray-900">{contact.customer_code}</span>
                </div>
              </div>
            )}
            {contact.email && (
              <div className="flex items-center space-x-3">
                <Mail className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('contacts.fields.email')}
                  </label>
                  <a href={`mailto:${contact.email}`} className="text-brand-600 hover:text-brand-700">
                    {contact.email}
                  </a>
                </div>
              </div>
            )}
            
            {contact.phone && (
              <div className="flex items-center space-x-3">
                <Phone className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('contacts.fields.phone')}
                  </label>
                  <a href={`tel:${contact.phone}`} className="text-brand-600 hover:text-brand-700">
                    {contact.phone}
                  </a>
                </div>
              </div>
            )}
            
            {contact.mobile && (
              <div className="flex items-center space-x-3">
                <Phone className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('contacts.fields.mobile')}
                  </label>
                  <a href={`tel:${contact.mobile}`} className="text-brand-600 hover:text-brand-700">
                    {contact.mobile}
                  </a>
                </div>
              </div>
            )}
            
            {contact.website && (
              <div className="flex items-center space-x-3">
                <Globe className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('contacts.fields.website')}
                  </label>
                  <a 
                    href={contact.website} 
                    target="_blank" 
                    rel="noopener noreferrer"
                    className="text-brand-600 hover:text-brand-700 flex items-center"
                  >
                    {contact.website}
                    <ExternalLink className="h-4 w-4 ml-1" />
                  </a>
                </div>
              </div>
            )}
            
            {contact.full_address && (
              <div className="flex items-start space-x-3">
                <MapPin className="h-5 w-5 text-gray-400 mt-0.5" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('contacts.fields.address')}
                  </label>
                  <p className="text-gray-900">{contact.full_address}</p>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Business Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.businessInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            {contact.industry && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.industry')}
                </label>
                <p className="text-gray-900">{contact.industry}</p>
              </div>
            )}
            
            {contact.employee_count && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.employeeCount')}
                </label>
                <p className="text-gray-900">{contact.employee_count.toLocaleString()}</p>
              </div>
            )}
            
            {contact.annual_revenue && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.annualRevenue')}
                </label>
                <p className="text-gray-900">{formatDT(contact.annual_revenue)}</p>
              </div>
            )}
            
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('contacts.fields.preferredContactMethod')}
              </label>
              <p className="text-gray-900">
                {t(`contacts.contactMethod.${contact.preferred_contact_method}`)}
              </p>
            </div>
            
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('contacts.fields.language')}
              </label>
              <p className="text-gray-900">
                {t(`contacts.languages.${contact.language}`)}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Notes */}
      {(contact.notes || contact.internal_notes) && (
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.notes')}</h3>
          </div>
          <div className="card-content space-y-4">
            {contact.notes && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.notes')}
                </label>
                <p className="text-gray-900 whitespace-pre-wrap">{contact.notes}</p>
              </div>
            )}
            
            {contact.internal_notes && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.internalNotes')}
                </label>
                <p className="text-gray-900 whitespace-pre-wrap">{contact.internal_notes}</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Historique commercial (CRM) */}
      {contact.is_customer && crmSummary && (crmSummary.opportunities?.length > 0 || crmSummary.quotes?.length > 0) && (
        <div className="card">
          <div className="card-header">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-medium">{t('crm.contactHistory', 'Historique commercial')}</h3>
              <Link to="/crm" className="text-sm text-brand-600 hover:text-brand-800">{t('crm.openPipeline', 'Ouvrir le pipeline →')}</Link>
            </div>
          </div>
          <div className="card-content space-y-3">
            <div className="flex flex-wrap gap-4 text-sm">
              <span className="text-gray-600">
                {t('crm.stats.winRate')} : <strong>{crmSummary.win_rate != null ? `${crmSummary.win_rate}%` : '—'}</strong>
              </span>
              <span className="text-gray-600">
                {t('crm.openAmount', 'En cours')} : <strong>{formatDT(crmSummary.open_amount)}</strong>
              </span>
              <span className="text-gray-600">
                {t('crm.wonLost', '{{won}} gagnée(s) · {{lost}} perdue(s)', { won: crmSummary.won, lost: crmSummary.lost })}
              </span>
            </div>
            {crmSummary.opportunities?.length > 0 && (
              <div className="divide-y divide-gray-100">
                {crmSummary.opportunities.slice(0, 5).map((o: any) => (
                  <div key={o.id} className="py-2 flex items-center justify-between gap-3 text-sm">
                    <span className="truncate text-gray-900">{o.title}</span>
                    <span className="flex items-center gap-3 shrink-0">
                      <span className="text-gray-500">{formatDT(o.amount)}</span>
                      <span className={`px-2 py-0.5 rounded-full text-xs ${
                        o.stage === 'won' ? 'bg-green-100 text-green-700'
                          : o.stage === 'lost' ? 'bg-red-100 text-red-600'
                            : 'bg-brand-100 text-brand-700'}`}>
                        {t(`crm.stages.${o.stage}`)}
                      </span>
                    </span>
                  </div>
                ))}
              </div>
            )}
            {/* Timeline : derniers échanges (appels, emails, WhatsApp…). */}
            {crmSummary.activities?.length > 0 && (
              <div>
                <p className="text-xs font-semibold text-gray-500 uppercase mb-1">{t('crm.timeline.title')}</p>
                <ul className="space-y-1">
                  {crmSummary.activities.slice(0, 5).map((a: any) => (
                    <li key={a.id} className="text-sm text-gray-700 flex items-center gap-2">
                      <span className="text-xs rounded bg-gray-100 px-1.5 py-0.5 text-gray-500 shrink-0">{a.kind_display || a.kind}</span>
                      <span className="truncate">{a.summary}</span>
                      <span className="text-xs text-gray-400 shrink-0 ml-auto">{formatDate(a.happened_at)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Related Information */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Sites */}
        <div className="card">
          <div className="card-header">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-medium">{t('contacts.relatedSites')}</h3>
              <div className="flex items-center space-x-2">
                <span className="text-sm text-gray-500">
                  {contactSites?.results?.length || 0} {t('contacts.sites')}
                </span>
                {canSites && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setShowSiteLinkModal(true)}
                    className="flex items-center"
                  >
                    <Plus className="h-4 w-4 mr-1" />
                    {t('contacts.linkSite')}
                  </Button>
                )}
              </div>
            </div>
          </div>
          <div className="card-content">
            {sitesLoading ? (
              <div className="flex justify-center py-4">
                <LoadingSpinner size="sm" />
              </div>
            ) : contactSites?.results?.length > 0 ? (
              <div className="space-y-3">
                {contactSites.results.map((site: any) => (
                  <div key={site.id} className="flex items-center justify-between p-3 border rounded-lg">
                    <div className="flex-1">
                      <div className="flex items-center space-x-2">
                        <MapPin className="h-4 w-4 text-gray-400" />
                        <div>
                          <h4 className="font-medium text-gray-900">{site.designation}</h4>
                          <p className="text-sm text-gray-500">{site.code}</p>
                          {site.full_address && (
                            <p className="text-xs text-gray-400 mt-1">{site.full_address}</p>
                          )}
                        </div>
                      </div>
                    </div>
                    {canSites && (
                      <div className="flex items-center space-x-2">
                        <Link to={`/sites/${site.id}`}>
                          <Button variant="ghost" size="sm">
                            <ExternalLink className="h-4 w-4" />
                          </Button>
                        </Link>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleUnlinkSite(site.id, site.designation)}
                          className="text-red-600 hover:text-red-700"
                          disabled={unlinkSiteMutation.isPending}
                        >
                          <X className="h-4 w-4" />
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-6 text-gray-500">
                <MapPin className="h-12 w-12 text-gray-300 mx-auto mb-2" />
                <p>{t('contacts.noSitesLinked')}</p>
                <p className="text-sm">{t('contacts.noSitesLinkedDesc')}</p>
              </div>
            )}
            
            {contactSites?.results?.length > 0 && (
              <div className="mt-4 pt-4 border-t">
                <Link to={`/sites?contact=${contact.id}`}>
                  <Button variant="outline" size="sm">
                    {t('contacts.viewAllSites')}
                  </Button>
                </Link>
              </div>
            )}
          </div>
        </div>

        {/* Contrats */}
        {!contractsDenied && (
          <div className="card">
            <div className="card-header">
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-medium">Contrats</h3>
                <Link to={`/contrats?contact=${contact.id}&new=1`}>
                  <Button variant="outline" size="sm">
                    <Plus className="h-4 w-4 mr-1" /> Nouveau contrat
                  </Button>
                </Link>
              </div>
            </div>
            <div className="card-content">
              {contracts.length === 0 ? (
                <p className="text-sm text-gray-500">Aucun contrat pour ce client.</p>
              ) : (
                <ul className="divide-y divide-gray-100 dark:divide-ink-700 text-sm">
                  {contracts.map((c) => {
                    const st = CONTRACT_STATUSES[c.status] || CONTRACT_STATUSES.draft
                    return (
                      <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                        <span>
                          <span className="font-medium">{c.contract_number}</span>
                          <span className="ml-2 text-gray-600 dark:text-gray-300">{c.title}</span>
                          <span className="ml-2 text-gray-400">{formatDate(c.start_date)} → {c.end_date ? formatDate(c.end_date) : 'sans fin'}</span>
                        </span>
                        <span className="flex items-center gap-3">
                          <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.color}`}>{st.label}</span>
                          <span className="tabular-nums">{formatDT(c.total_value)}</span>
                        </span>
                      </li>
                    )
                  })}
                </ul>
              )}
              {contracts.length > 0 && (
                <Link to={`/contrats?contact=${contact.id}`}
                      className="mt-3 inline-block text-sm text-brand-600 hover:underline">
                  Gérer les contrats de ce client
                </Link>
              )}
            </div>
          </div>
        )}

        {/* Conventions */}
        <div className="card">
          <div className="card-header">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-medium">{t('contacts.conventions.title')}</h3>
              <span className="text-sm text-gray-500">
                {contact.conventions?.length || 0} {t('contacts.conventions.title')}
              </span>
            </div>
          </div>
          <div className="card-content">
            {contact.conventions && contact.conventions.length > 0 ? (
              <div className="space-y-4">
                {contact.conventions.map((convention: any, index: number) => (
                  <div key={convention.id || index} className="border rounded-lg p-4 bg-gray-50">
                    {/* Convention Header */}
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-4">
                      {convention.date_convention && (
                        <div>
                          <label className="block text-sm font-medium text-gray-700 mb-1">
                            {t('contacts.conventions.dateConvention')}
                          </label>
                          <p className="text-gray-900">{formatDate(convention.date_convention)}</p>
                        </div>
                      )}
                      {convention.date_start && (
                        <div>
                          <label className="block text-sm font-medium text-gray-700 mb-1">
                            {t('contacts.conventions.dateStart')}
                          </label>
                          <p className="text-gray-900">{formatDate(convention.date_start)}</p>
                        </div>
                      )}
                      {convention.date_end && (
                        <div>
                          <label className="block text-sm font-medium text-gray-700 mb-1">
                            {t('contacts.conventions.dateEnd')}
                          </label>
                          <p className="text-gray-900">{formatDate(convention.date_end)}</p>
                        </div>
                      )}
                    </div>

                    {/* Article Information */}
                    {convention.article && (
                      <div className="mb-4">
                        <label className="block text-sm font-medium text-gray-700 mb-1">
                          {t('contacts.conventions.article')}
                        </label>
                        <p className="text-gray-900">{convention.article_name || `Article ID: ${convention.article}`}</p>
                      </div>
                    )}

                    {/* Monthly Values */}
                    <div>
                      <h4 className="font-medium text-gray-900 mb-3">{t('contacts.conventions.monthlyValues')}</h4>
                      <div className="overflow-x-auto">
                        <div className="grid grid-cols-6 lg:grid-cols-12 gap-2 text-sm">
                          {([
                            'january', 'february', 'march', 'april', 'may', 'june',
                            'july', 'august', 'september', 'october', 'november', 'december'
                          ] as const).map((month) => (
                            <div key={month} className="text-center">
                              <div className="font-medium text-gray-600 mb-1 text-xs">
                                {t(`contacts.conventions.months.${month}`).substr(0, 3)}
                              </div>
                              <div className="bg-white border rounded px-2 py-1">
                                {convention[month] || 0}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-6 text-gray-500">
                <FileText className="h-12 w-12 text-gray-300 mx-auto mb-2" />
                <p>{t('contacts.noConventions')}</p>
                <p className="text-sm">{t('contacts.noConventionsDesc')}</p>
              </div>
            )}
          </div>
        </div>

      </div>

      {/* Site Link Modal */}
      {showSiteLinkModal && (
        <div className="fixed inset-0 z-50 overflow-y-auto">
          <div className="flex items-end justify-center min-h-screen pt-4 px-4 pb-20 text-center sm:block sm:p-0">
            {/* Background overlay */}
            <div 
              className="fixed inset-0 bg-gray-500 bg-opacity-75 transition-opacity"
              onClick={() => setShowSiteLinkModal(false)}
            />
            
            {/* Modal */}
            <div className="inline-block align-bottom bg-white rounded-lg text-left overflow-hidden shadow-xl transform transition-all sm:my-8 sm:align-middle sm:max-w-lg sm:w-full">
              <div className="bg-white px-4 pt-5 pb-4 sm:p-6 sm:pb-4">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="text-lg font-medium text-gray-900">
                    {t('contacts.linkSiteToContact')}
                  </h3>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setShowSiteLinkModal(false)}
                  >
                    <X className="h-4 w-4" />
                  </Button>
                </div>
                
                <div className="max-h-96 overflow-y-auto">
                  {availableSites?.length > 0 ? (
                    <div className="space-y-2">
                      {availableSites.map((site: any) => (
                        <div
                          key={site.id}
                          className="flex items-center justify-between p-3 border rounded-lg hover:bg-gray-50"
                        >
                          <div className="flex items-center space-x-3">
                            <MapPin className="h-4 w-4 text-gray-400" />
                            <div>
                              <h4 className="font-medium text-gray-900">{site.designation}</h4>
                              <p className="text-sm text-gray-500">{site.code}</p>
                              {site.full_address && (
                                <p className="text-xs text-gray-400">{site.full_address}</p>
                              )}
                            </div>
                          </div>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              handleLinkSite(site.id)
                              setShowSiteLinkModal(false)
                            }}
                            disabled={linkSiteMutation.isPending}
                          >
                            {t('contacts.link')}
                          </Button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="text-center py-8 text-gray-500">
                      <MapPin className="h-12 w-12 text-gray-300 mx-auto mb-2" />
                      <p>{t('contacts.noAvailableSites')}</p>
                      <p className="text-sm">{t('contacts.noAvailableSitesDesc')}</p>
                      <div className="mt-4">
                        <Link to="/sites/new">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setShowSiteLinkModal(false)}
                          >
                            <Plus className="h-4 w-4 mr-1" />
                            {t('sites.createSite')}
                          </Button>
                        </Link>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* QR Code (identifiant unique) */}
      <ContactQrCode contactId={contact.id} contactName={contact.display_name} />

      {/* Contrats & documents */}
      <ContactDocuments contactId={contact.id} />

      {/* Fil de discussion : ce qui se disait jusqu'ici dans les messageries
          personnelles et disparaissait avec la personne qui l'avait dit. */}
      <CommentThread
        target="contacts.contact"
        objectId={contact.id}
        title="Notes et échanges internes"
      />
    </div>
  )
}

export default ContactDetail
