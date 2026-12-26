import React from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { 
  ArrowLeft, Edit, Trash2, Phone, Mail, MapPin, Building, 
  Users, Shield, Car, Wifi, Thermometer 
} from 'lucide-react'

import { apiService } from '../../../services/api'
import { formatDT } from '../../../utils/currency'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import SiteQrCode from './SiteQrCode'

const SiteDetail: React.FC = () => {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { data: site, isLoading, error } = useQuery({
    queryKey: ['site', id],
    queryFn: () => apiService.getSite(Number(id)),
    enabled: Boolean(id),
  })

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: () => apiService.deleteSite(Number(id)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sites'] })
      toast.success(t('sites.messages.deleteSuccess'))
      navigate('/sites')
    },
    onError: (error: any) => {
      console.error('Error deleting site:', error)
      toast.error(error.response?.data?.message || t('sites.errors.deleteFailed'))
    }
  })

  const handleDelete = () => {
    if (site && window.confirm(t('sites.confirmDelete', { name: site.designation }))) {
      deleteMutation.mutate()
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error || !site) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600">{t('sites.errors.notFound')}</p>
        <Link to="/sites">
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
            onClick={() => navigate('/sites')}
            className="flex items-center"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            {t('common.back')}
          </Button>
          <div className="flex items-center space-x-3">
            <Building className="h-8 w-8 text-brand-600" />
            <div>
              <h1 className="text-2xl font-bold text-gray-900">
                {site.code} - {site.designation}
              </h1>
              {site.contact_name && (
                <p className="text-gray-600">
                  {t('sites.contact')}: {site.contact_name}
                </p>
              )}
            </div>
          </div>
        </div>
        
        <div className="flex items-center space-x-2">
          <Link to={`/sites/${site.id}/edit`}>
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
        <span className={`inline-flex px-3 py-1 text-sm font-semibold rounded-full ${
          site.status === 'active' ? 'bg-green-100 text-green-800' :
          site.status === 'inactive' ? 'bg-gray-100 text-gray-800' :
          site.status === 'maintenance' ? 'bg-yellow-100 text-yellow-800' :
          'bg-red-100 text-red-800'
        }`}>
          {t(`sites.status.${site.status}`)}
        </span>
        
        <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-gray-100 text-gray-800">
          {t(`sites.types.${site.site_type}`)}
        </span>
        
        {site.is_open_now && (
          <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-green-100 text-green-800">
            {t('sites.openNow')}
          </span>
        )}
      </div>

      {/* Site Information Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Basic Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.basicInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            {site.description && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.description')}
                </label>
                <p className="text-gray-900">{site.description}</p>
              </div>
            )}
            
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.code')}
                </label>
                <p className="text-gray-900">{site.code}</p>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.type')}
                </label>
                <p className="text-gray-900">{t(`sites.types.${site.site_type}`)}</p>
              </div>
            </div>
            
            {site.category_name && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.category')}
                </label>
                <p className="text-gray-900">{site.category_name}</p>
              </div>
            )}
          </div>
        </div>

        {/* Contact Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.contactInformation')}</h3>
          </div>
          <div className="card-content space-y-6">
            {/* Linked Contact Information */}
            {site.contact_details && (
              <div>
                <h4 className="text-md font-medium text-gray-900 mb-3 flex items-center">
                  <Building className="h-5 w-5 text-brand-600 mr-2" />
                  {t('sites.linkedContact')}
                </h4>
                <div className="bg-gray-50 p-4 rounded-lg space-y-3">
                  <div className="flex items-center space-x-3">
                    <Users className="h-4 w-4 text-gray-400" />
                    <div>
                      <label className="block text-sm font-medium text-gray-700">
                        {t('contacts.fields.displayName')}
                      </label>
                      <p className="text-gray-900">{site.contact_details.display_name}</p>
                    </div>
                  </div>
                  
                  {site.contact_details.phone && (
                    <div className="flex items-center space-x-3">
                      <Phone className="h-4 w-4 text-gray-400" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('contacts.fields.phone')}
                        </label>
                        <a href={`tel:${site.contact_details.phone}`} className="text-brand-600 hover:text-brand-700">
                          {site.contact_details.phone}
                        </a>
                      </div>
                    </div>
                  )}
                  
                  {site.contact_details.mobile && (
                    <div className="flex items-center space-x-3">
                      <Phone className="h-4 w-4 text-gray-400" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('contacts.fields.mobile')}
                        </label>
                        <a href={`tel:${site.contact_details.mobile}`} className="text-brand-600 hover:text-brand-700">
                          {site.contact_details.mobile}
                        </a>
                      </div>
                    </div>
                  )}
                  
                  {site.contact_details.email && (
                    <div className="flex items-center space-x-3">
                      <Mail className="h-4 w-4 text-gray-400" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('contacts.fields.email')}
                        </label>
                        <a href={`mailto:${site.contact_details.email}`} className="text-brand-600 hover:text-brand-700">
                          {site.contact_details.email}
                        </a>
                      </div>
                    </div>
                  )}
                  
                  {site.contact_details.address && (
                    <div className="flex items-start space-x-3">
                      <MapPin className="h-4 w-4 text-gray-400 mt-0.5" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('contacts.fields.address')}
                        </label>
                        <p className="text-gray-900">{site.contact_details.address}</p>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Site-specific Contact Information */}
            {(site.phone || site.email || site.contact_person || site.full_address) && (
              <div>
                <h4 className="text-md font-medium text-gray-900 mb-3">
                  {t('sites.siteSpecificContact')}
                </h4>
                <div className="space-y-3">
                  {site.phone && (
                    <div className="flex items-center space-x-3">
                      <Phone className="h-5 w-5 text-gray-400" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('sites.fields.phone')}
                        </label>
                        <a href={`tel:${site.phone}`} className="text-brand-600 hover:text-brand-700">
                          {site.phone}
                        </a>
                      </div>
                    </div>
                  )}
                  
                  {site.email && (
                    <div className="flex items-center space-x-3">
                      <Mail className="h-5 w-5 text-gray-400" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('sites.fields.email')}
                        </label>
                        <a href={`mailto:${site.email}`} className="text-brand-600 hover:text-brand-700">
                          {site.email}
                        </a>
                      </div>
                    </div>
                  )}
                  
                  {site.contact_person && (
                    <div className="flex items-center space-x-3">
                      <Users className="h-5 w-5 text-gray-400" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('sites.fields.contactPerson')}
                        </label>
                        <p className="text-gray-900">{site.contact_person}</p>
                      </div>
                    </div>
                  )}
                  
                  {site.full_address && (
                    <div className="flex items-start space-x-3">
                      <MapPin className="h-5 w-5 text-gray-400 mt-0.5" />
                      <div>
                        <label className="block text-sm font-medium text-gray-700">
                          {t('sites.fields.address')}
                        </label>
                        <p className="text-gray-900">{site.full_address}</p>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* QR Code du site */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <SiteQrCode siteId={site.id} siteName={`${site.code} - ${site.designation}`} />
      </div>

      {/* Operational Information */}
      <div className="card">
        <div className="card-header">
          <h3 className="text-lg font-medium">{t('sites.operationalInformation')}</h3>
        </div>
        <div className="card-content">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {site.unit_price_per_passage_per_month && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.unitPricePerPassagePerMonth')}
                </label>
                <p className="text-gray-900">{formatDT(site.unit_price_per_passage_per_month)}</p>
              </div>
            )}
            
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('sites.fields.status')}
              </label>
              <span className={`inline-flex px-3 py-1 text-sm font-semibold rounded-full ${
                site.status === 'active' ? 'bg-green-100 text-green-800' :
                site.status === 'inactive' ? 'bg-gray-100 text-gray-800' :
                site.status === 'maintenance' ? 'bg-yellow-100 text-yellow-800' :
                'bg-red-100 text-red-800'
              }`}>
                {t(`sites.status.${site.status}`)}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Features */}
      <div className="card">
        <div className="card-header">
          <h3 className="text-lg font-medium">{t('sites.featuresTitle')}</h3>
        </div>
        <div className="card-content">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className={`flex items-center space-x-2 ${site.has_security ? 'text-green-600' : 'text-gray-400'}`}>
              <Shield className="h-5 w-5" />
              <span>{t('sites.features.security')}</span>
            </div>
            <div className={`flex items-center space-x-2 ${site.has_parking ? 'text-green-600' : 'text-gray-400'}`}>
              <Car className="h-5 w-5" />
              <span>{t('sites.features.parking')}</span>
            </div>
            <div className={`flex items-center space-x-2 ${site.has_wifi ? 'text-green-600' : 'text-gray-400'}`}>
              <Wifi className="h-5 w-5" />
              <span>{t('sites.features.wifi')}</span>
            </div>
            <div className={`flex items-center space-x-2 ${site.has_ac ? 'text-green-600' : 'text-gray-400'}`}>
              <Thermometer className="h-5 w-5" />
              <span>{t('sites.features.ac')}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Notes */}
      {(site.notes || site.internal_notes) && (
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.notes')}</h3>
          </div>
          <div className="card-content space-y-4">
            {site.notes && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.notes')}
                </label>
                <p className="text-gray-900 whitespace-pre-wrap">{site.notes}</p>
              </div>
            )}
            
            {site.internal_notes && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.internalNotes')}
                </label>
                <p className="text-gray-900 whitespace-pre-wrap">{site.internal_notes}</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Related Information */}
      <div className="card">
        <div className="card-header">
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-medium">{t('sites.relatedVisits')}</h3>
            <span className="text-sm text-gray-500">
              {site.visits_count || 0} {t('sites.visits')}
            </span>
          </div>
        </div>
        <div className="card-content">
          <Link to={`/sites/${site.id}/visits`}>
            <Button variant="outline" size="sm">
              {t('sites.viewVisits')}
            </Button>
          </Link>
        </div>
      </div>
    </div>
  )
}

export default SiteDetail
