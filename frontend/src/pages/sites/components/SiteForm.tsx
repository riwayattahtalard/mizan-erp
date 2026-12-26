import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Save, ArrowLeft } from 'lucide-react'

import { 
  SiteFormData, 
  SITE_TYPE_OPTIONS, 
  SITE_STATUS_OPTIONS 
} from '../../../types/site'
import { Contact } from '../../../types/contact'

// Service frequency options to match backend model
const SERVICE_FREQUENCY_OPTIONS = [
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'on_demand', label: 'On Demand' },
] as const
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LocationPicker from '../../../components/ui/LocationPicker'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import CustomFieldInputs from '../../../components/customfields/CustomFieldInputs'

const SiteForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const isEditing = Boolean(id)

  const [formData, setFormData] = useState<SiteFormData>({
    code: '',
    // Champs ajoutés par la société (apps.customfields).
    custom_data: {},

    designation: '',
    description: '',
    contacts: [],
    address: '',
    street: '',
    street2: '',
    city: '',
    zip_code: '',
    state: '',
    country: undefined,
    latitude: undefined,
    longitude: undefined,
    phone: '',
    email: '',
    contact_person: '',
    site_type: 'office',
    category: undefined,
    opening_hours: {},
    capacity: undefined,
    area_sqm: undefined,
    unit_price_per_passage_per_month: undefined,
    monthly_rent: undefined,
    security_deposit: undefined,
    service_frequency: 'monthly',
    has_security: false,
    has_parking: false,
    has_wifi: false,
    has_ac: false,
    equipment_list: [],
    assigned_user: undefined,
    status: 'active',
    activation_date: '',
    deactivation_date: '',
    next_visit_date: '',
    notes: '',
    internal_notes: ''
  })

  const [errors, setErrors] = useState<Record<string, string>>({})

  // Fetch site data for editing
  const { data: site, isLoading } = useQuery({
    queryKey: ['site', id],
    queryFn: () => apiService.getSite(Number(id)),
    enabled: isEditing,
  })

  // Fetch contacts for dropdown
  const { data: contactsData } = useQuery({
    queryKey: ['contacts', { page_size: 1000 }],
    queryFn: () => apiService.getContacts({ page_size: 1000 }),
  })

  const contacts = contactsData?.results || []

  // Update form data when site data is loaded
  useEffect(() => {
    if (site) {
      setFormData({
        code: site.code || '',
        custom_data: (site as any).custom_data || {},

        designation: site.designation || '',
        description: site.description || '',
        contacts: site.contacts || [],
        address: site.address || '',
        street: site.street || '',
        street2: site.street2 || '',
        city: site.city || '',
        zip_code: site.zip_code || '',
        state: site.state || '',
        country: site.country,
        latitude: site.latitude,
        longitude: site.longitude,
        phone: site.phone || '',
        email: site.email || '',
        contact_person: site.contact_person || '',
        site_type: site.site_type || 'office',
        category: site.category,
        opening_hours: site.opening_hours || {},
        capacity: site.capacity,
        area_sqm: site.area_sqm,
        unit_price_per_passage_per_month: site.unit_price_per_passage_per_month,
        monthly_rent: site.monthly_rent,
        security_deposit: site.security_deposit,
        service_frequency: site.service_frequency || 'monthly',
        has_security: site.has_security || false,
        has_parking: site.has_parking || false,
        has_wifi: site.has_wifi || false,
        has_ac: site.has_ac || false,
        equipment_list: site.equipment_list || [],
        assigned_user: site.assigned_user,
        status: site.status || 'active',
        activation_date: site.activation_date || '',
        deactivation_date: site.deactivation_date || '',
        next_visit_date: site.next_visit_date || '',
        notes: site.notes || '',
        internal_notes: site.internal_notes || ''
      })
    }
  }, [site])

  // Create mutation
  const createMutation = useMutation({
    mutationFn: (data: SiteFormData) => apiService.createSite(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sites'] })
      toast.success(t('sites.messages.createSuccess'))
      navigate('/sites')
    },
    onError: (error: any) => {
      console.error('Error creating site:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      toast.error(error.response?.data?.message || t('sites.errors.createFailed'))
    }
  })

  // Update mutation
  const updateMutation = useMutation({
    mutationFn: (data: SiteFormData) => apiService.updateSite(Number(id), data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sites'] })
      queryClient.invalidateQueries({ queryKey: ['site', id] })
      toast.success(t('sites.messages.updateSuccess'))
      navigate('/sites')
    },
    onError: (error: any) => {
      console.error('Error updating site:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      toast.error(error.response?.data?.message || t('sites.errors.updateFailed'))
    }
  })

  const handleInputChange = (field: keyof SiteFormData, value: any) => {
    setFormData(prev => ({ ...prev, [field]: value }))
    // Clear error when user starts typing
    if (errors[field]) {
      setErrors(prev => ({ ...prev, [field]: '' }))
    }
  }

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {}

    if (!formData.code.trim()) {
      newErrors.code = t('sites.validation.codeRequired')
    }
    if (!formData.designation.trim()) {
      newErrors.designation = t('sites.validation.designationRequired')
    }
    if (!formData.contacts || formData.contacts.length === 0) {
      newErrors.contacts = t('sites.validation.contactsRequired')
    }
    if (formData.email && !/\S+@\S+\.\S+/.test(formData.email)) {
      newErrors.email = t('sites.validation.emailInvalid')
    }

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    
    if (!validateForm()) {
      return
    }

    if (isEditing) {
      updateMutation.mutate(formData)
    } else {
      createMutation.mutate(formData)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  const isSubmitting = createMutation.isPending || updateMutation.isPending

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center space-x-4">
        <Button
          variant="outline"
          onClick={() => navigate('/sites')}
          className="flex items-center"
        >
          <ArrowLeft className="h-4 w-4 mr-2" />
          {t('common.back')}
        </Button>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            {isEditing ? t('sites.editSite') : t('sites.createSite')}
          </h1>
          <p className="text-gray-600">
            {isEditing 
              ? t('sites.editDescription') 
              : t('sites.createDescription')
            }
          </p>
        </div>
      </div>

      {/* Form */}
      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Basic Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.basicInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('sites.fields.code')}
                value={formData.code}
                onChange={(e) => handleInputChange('code', e.target.value)}
                error={errors.code}
                required
              />
              <Input
                label={t('sites.fields.designation')}
                value={formData.designation}
                onChange={(e) => handleInputChange('designation', e.target.value)}
                error={errors.designation}
                required
              />
            </div>
            
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('sites.fields.description')}
              </label>
              <textarea
                value={formData.description}
                onChange={(e) => handleInputChange('description', e.target.value)}
                rows={3}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                placeholder={t('sites.placeholders.description')}
              />
            </div>
            
            <div className="grid grid-cols-1 md:grid-2 gap-4">
              <div className="md:col-span-2">
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.contacts')} *
                </label>
                <select
                  multiple
                  value={formData.contacts.map(String)}
                  onChange={(e) => {
                    const selectedOptions = Array.from(e.target.selectedOptions)
                    const selectedContacts = selectedOptions.map(option => Number(option.value))
                    handleInputChange('contacts', selectedContacts)
                  }}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 min-h-[120px]"
                  required
                >
                  <option value="" disabled>{t('sites.placeholders.selectContacts')}</option>
                  {contacts.map((contact: Contact) => (
                    <option key={contact.id} value={contact.id}>
                      {contact.display_name}
                    </option>
                  ))}
                </select>
                {errors.contacts && (
                  <p className="mt-1 text-sm text-red-600">{errors.contacts}</p>
                )}
              </div>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.type')}
                </label>
                <select
                  value={formData.site_type}
                  onChange={(e) => handleInputChange('site_type', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  {SITE_TYPE_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {t(`sites.types.${option.value}`)}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </div>

        {/* Address Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.addressInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <Input
              label={t('sites.fields.address')}
              value={formData.address}
              onChange={(e) => handleInputChange('address', e.target.value)}
              error={errors.address}
            />

            <Input
              label={t('sites.fields.street')}
              value={formData.street}
              onChange={(e) => handleInputChange('street', e.target.value)}
              error={errors.street}
            />

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Input
                label={t('sites.fields.city')}
                value={formData.city}
                onChange={(e) => handleInputChange('city', e.target.value)}
                error={errors.city}
              />
              <Input
                label={t('sites.fields.zipCode')}
                value={formData.zip_code}
                onChange={(e) => handleInputChange('zip_code', e.target.value)}
                error={errors.zip_code}
              />
              <Input
                label={t('sites.fields.state')}
                value={formData.state}
                onChange={(e) => handleInputChange('state', e.target.value)}
                error={errors.state}
              />
            </div>
          </div>
        </div>

        {/* Position géographique (pour la carte et l'optimisation de tournées) */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.geoSection', 'Situer sur la carte')}</h3>
          </div>
          <div className="card-content">
            <LocationPicker
              lat={formData.latitude ?? null}
              lng={formData.longitude ?? null}
              onChange={(la, ln) => setFormData(prev => ({ ...prev, latitude: la ?? undefined, longitude: ln ?? undefined }))}
            />
          </div>
        </div>

        {/* Contact Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.contactInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('sites.fields.phone')}
                type="tel"
                value={formData.phone}
                onChange={(e) => handleInputChange('phone', e.target.value)}
                error={errors.phone}
              />
              <Input
                label={t('sites.fields.email')}
                type="email"
                value={formData.email}
                onChange={(e) => handleInputChange('email', e.target.value)}
                error={errors.email}
              />
            </div>

            <Input
              label={t('sites.fields.contactPerson')}
              value={formData.contact_person}
              onChange={(e) => handleInputChange('contact_person', e.target.value)}
              error={errors.contact_person}
            />
          </div>
        </div>

        {/* Operational Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.operationalInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('sites.fields.unitPricePerPassagePerMonth')}
                type="number"
                step="0.001"
                value={formData.unit_price_per_passage_per_month || ''}
                onChange={(e) => handleInputChange('unit_price_per_passage_per_month', e.target.value ? Number(e.target.value) : undefined)}
                error={errors.unit_price_per_passage_per_month}
              />
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('sites.fields.status')}
                </label>
                <select
                  value={formData.status}
                  onChange={(e) => handleInputChange('status', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  {SITE_STATUS_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {t(`sites.status.${option.value}`)}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </div>

        {/* Service Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.serviceInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('sites.fields.serviceFrequency')}
              </label>
              <select
                value={formData.service_frequency}
                onChange={(e) => handleInputChange('service_frequency', e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
              >
                {SERVICE_FREQUENCY_OPTIONS.map(option => (
                  <option key={option.value} value={option.value}>
                    {t(`sites.serviceFrequency.${option.value}`)}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Input
                label={t('sites.fields.activationDate')}
                type="date"
                value={formData.activation_date}
                onChange={(e) => handleInputChange('activation_date', e.target.value)}
                error={errors.activation_date}
              />
              <Input
                label={t('sites.fields.deactivationDate')}
                type="date"
                value={formData.deactivation_date}
                onChange={(e) => handleInputChange('deactivation_date', e.target.value)}
                error={errors.deactivation_date}
              />
              <Input
                label={t('sites.fields.nextVisitDate')}
                type="date"
                value={formData.next_visit_date}
                onChange={(e) => handleInputChange('next_visit_date', e.target.value)}
                error={errors.next_visit_date}
              />
            </div>
          </div>
        </div>

        {/* Features */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.featuresTitle')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.has_security}
                  onChange={(e) => handleInputChange('has_security', e.target.checked)}
                  className="mr-2"
                />
                {t('sites.features.security')}
              </label>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.has_parking}
                  onChange={(e) => handleInputChange('has_parking', e.target.checked)}
                  className="mr-2"
                />
                {t('sites.features.parking')}
              </label>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.has_wifi}
                  onChange={(e) => handleInputChange('has_wifi', e.target.checked)}
                  className="mr-2"
                />
                {t('sites.features.wifi')}
              </label>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.has_ac}
                  onChange={(e) => handleInputChange('has_ac', e.target.checked)}
                  className="mr-2"
                />
                {t('sites.features.ac')}
              </label>
            </div>
          </div>
        </div>

        {/* Notes */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('sites.notes')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('sites.fields.notes')}
              </label>
              <textarea
                value={formData.notes}
                onChange={(e) => handleInputChange('notes', e.target.value)}
                rows={3}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                placeholder={t('sites.placeholders.notes')}
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('sites.fields.internalNotes')}
              </label>
              <textarea
                value={formData.internal_notes}
                onChange={(e) => handleInputChange('internal_notes', e.target.value)}
                rows={3}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                placeholder={t('sites.placeholders.internalNotes')}
              />
            </div>
          </div>
        </div>

        <CustomFieldInputs
          card
          target="sites.site"
          value={(formData as any).custom_data || {}}
          onChange={(valeurs) => handleInputChange('custom_data' as any, valeurs)}
          disabled={isSubmitting}
          title="Informations complémentaires"
        />

        {/* Form Actions */}
        <div className="flex items-center justify-end space-x-4 pt-6 border-t border-gray-200">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate('/sites')}
            disabled={isSubmitting}
          >
            {t('common.cancel')}
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={isSubmitting}
            className="flex items-center"
          >
            {isSubmitting ? (
              <LoadingSpinner size="sm" className="mr-2" />
            ) : (
              <Save className="h-4 w-4 mr-2" />
            )}
            {isEditing ? t('common.update') : t('common.create')}
          </Button>
        </div>
      </form>
    </div>
  )
}

export default SiteForm
