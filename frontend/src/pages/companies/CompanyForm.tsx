import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Save, ArrowLeft, Upload, X, FileText } from 'lucide-react'

import { CompanyFormData, Currency, COMPANY_PLAN_OPTIONS } from '../../types/company'
import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import Input from '../../components/ui/Input'
import ContactSelect from '../../components/ui/ContactSelect'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

const CompanyForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const isEditing = Boolean(id)

  const [formData, setFormData] = useState<CompanyFormData>({
    name: '',
    legal_name: '',
    description: '',
    registration_number: '',
    tax_id: '',
    street: '',
    street2: '',
    city: '',
    zip_code: '',
    state: '',
    country: undefined,
    phone: '',
    mobile: '',
    email: '',
    website: '',
    business_sector: '',
    bank_name: '',
    bank_agency: '',
    bank_rib: '',
    plan: 'starter',
    default_currency: undefined,
    // Profil fiscal : calendrier des échéances légales (apps.fiscal.deadlines).
    taxpayer_type: 'morale',
    is_vat_registered: true,
    has_employees: true,
  })

  const [errors, setErrors] = useState<Record<string, string>>({})
  // Logo: a newly picked File (uploaded on save) and a preview URL (new or existing).
  const [logoFile, setLogoFile] = useState<File | null>(null)
  const [logoPreview, setLogoPreview] = useState<string | null>(null)

  // Paramètres d'envoi email (méthode + SMTP propre à la société).
  const EMAIL_DEFAULTS = {
    method: 'default', smtp_host: '', smtp_port: 587, smtp_use_tls: true,
    smtp_user: '', smtp_password: '', from_email: '', from_name: '',
  }
  const [emailSettings, setEmailSettings] = useState<Record<string, any>>(EMAIL_DEFAULTS)
  const [testingEmail, setTestingEmail] = useState(false)
  const [testEmailTo, setTestEmailTo] = useState('')

  // Paiement en ligne (portail client) : passerelle tunisienne par société.
  const PAYMENT_DEFAULTS = { gateway: 'none', api_key: '', wallet_id: '', base_url: '' }
  const [paymentSettings, setPaymentSettings] = useState<Record<string, any>>(PAYMENT_DEFAULTS)
  const setPayment = (key: string, value: any) => setPaymentSettings((prev) => ({ ...prev, [key]: value }))

  // Relances SMS : passerelle HTTP générique (URL gabarit {phone}/{message}).
  const SMS_DEFAULTS = { enabled: false, method: 'GET', url: '' }
  const [smsSettings, setSmsSettings] = useState<Record<string, any>>(SMS_DEFAULTS)
  const setSms = (key: string, value: any) => setSmsSettings((prev) => ({ ...prev, [key]: value }))

  // Relances d'impayés (désactivées par défaut ; tous les clients ou sélection).
  const REMINDER_DEFAULTS = {
    enabled: false, days: [7, 15, 30], mode: 'all',
    contact_ids: [] as number[], min_due_date: '',
  }
  const [reminderSettings, setReminderSettings] = useState<Record<string, any>>(REMINDER_DEFAULTS)
  const [reminderContacts, setReminderContacts] = useState<{ id: number; name: string }[]>([])
  const setReminder = (key: string, value: any) => setReminderSettings((prev) => ({ ...prev, [key]: value }))
  const setEmail = (key: string, value: any) => setEmailSettings((prev) => ({ ...prev, [key]: value }))

  const handleEmailTest = async () => {
    if (!isEditing) return
    setTestingEmail(true)
    try {
      const res = await apiService.testCompanyEmail(Number(id), emailSettings, testEmailTo.trim() || undefined)
      toast.success(res.message || t('companies.email.testOk'))
    } catch (err: any) {
      toast.error(err?.response?.data?.error || t('companies.email.testFailed'))
    } finally {
      setTestingEmail(false)
    }
  }

  // Fetch company data for editing
  const { data: company, isLoading } = useQuery({
    queryKey: ['company', id],
    queryFn: () => apiService.getCompany(Number(id)),
    enabled: isEditing,
  })

  // Currencies for the default-currency selector
  const { data: currencies = [] } = useQuery<Currency[]>({
    queryKey: ['currencies'],
    queryFn: () => apiService.getCurrencies(),
    staleTime: 60 * 60 * 1000,
  })

  const handleLogoChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setLogoFile(file)
    setLogoPreview(URL.createObjectURL(file))
  }

  const clearLogo = () => {
    setLogoFile(null)
    setLogoPreview(company?.logo || null)
  }

  // Update form data when company data is loaded
  useEffect(() => {
    if (company) {
      setFormData({
        name: company.name || '',
        legal_name: company.legal_name || '',
        description: company.description || '',
        registration_number: company.registration_number || '',
        tax_id: company.tax_id || '',
        street: company.street || '',
        street2: company.street2 || '',
        city: company.city || '',
        zip_code: company.zip_code || '',
        state: company.state || '',
        country: company.country,
        phone: company.phone || '',
        mobile: company.mobile || '',
        email: company.email || '',
        website: company.website || '',
        business_sector: company.business_sector || '',
        bank_name: company.bank_name || '',
        bank_agency: company.bank_agency || '',
        bank_rib: company.bank_rib || '',
        plan: company.plan || 'starter',
        default_currency: company.default_currency,
        taxpayer_type: company.taxpayer_type || 'morale',
        is_vat_registered: company.is_vat_registered ?? true,
        has_employees: company.has_employees ?? true,
      })
      if (company.logo) setLogoPreview(company.logo)
      setEmailSettings({ ...EMAIL_DEFAULTS, ...(company.email_settings || {}) })
      setPaymentSettings({ ...PAYMENT_DEFAULTS, ...(company.payment_settings || {}) })
      setSmsSettings({ ...SMS_DEFAULTS, ...(company.sms_settings || {}) })
      const rs = { ...REMINDER_DEFAULTS, ...(company.reminder_settings || {}) }
      setReminderSettings(rs)
      if (rs.contact_ids?.length) {
        // Charge les noms des clients sélectionnés pour l'affichage en puces.
        apiService.get('/contacts/', { params: { id__in: rs.contact_ids.join(','), page_size: 100 } })
          .then((d: any) => setReminderContacts((d.results ?? d).filter((c: any) => rs.contact_ids.includes(c.id)).map((c: any) => ({ id: c.id, name: c.name }))))
          .catch(() => {})
      }
    }
  }, [company])

  // Create mutation
  const createMutation = useMutation({
    mutationFn: (data: CompanyFormData) => apiService.createCompany(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['companies'] })
      toast.success(t('companies.messages.createSuccess'))
      navigate('/companies')
    },
    onError: (error: any) => {
      console.error('Error creating company:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      toast.error(error.response?.data?.message || t('companies.errors.createFailed'))
    }
  })

  // Update mutation
  const updateMutation = useMutation({
    mutationFn: (data: CompanyFormData) => apiService.updateCompany(Number(id), data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['companies'] })
      queryClient.invalidateQueries({ queryKey: ['company', id] })
      toast.success(t('companies.messages.updateSuccess'))
      navigate('/companies')
    },
    onError: (error: any) => {
      console.error('Error updating company:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      toast.error(error.response?.data?.message || t('companies.errors.updateFailed'))
    }
  })

  const handleInputChange = (field: keyof CompanyFormData, value: any) => {
    setFormData(prev => ({ ...prev, [field]: value }))
    // Clear error when user starts typing
    if (errors[field]) {
      setErrors(prev => ({ ...prev, [field]: '' }))
    }
  }

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {}

    if (!formData.name.trim()) {
      newErrors.name = t('companies.validation.nameRequired')
    }
    if (!formData.legal_name.trim()) {
      newErrors.legal_name = t('companies.validation.legalNameRequired')
    }
    if (!formData.registration_number.trim()) {
      newErrors.registration_number = t('companies.validation.registrationNumberRequired')
    }
    if (!formData.tax_id.trim()) {
      newErrors.tax_id = t('companies.validation.taxIdRequired')
    }
    if (!formData.email.trim()) {
      newErrors.email = t('companies.validation.emailRequired')
    } else if (!/\S+@\S+\.\S+/.test(formData.email)) {
      newErrors.email = t('companies.validation.emailInvalid')
    }
    if (!formData.phone.trim()) {
      newErrors.phone = t('companies.validation.phoneRequired')
    }

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()

    if (!validateForm()) {
      return
    }

    // Attach the freshly picked logo File (if any); the API switches to multipart.
    const payload: CompanyFormData & { email_settings?: any; reminder_settings?: any; payment_settings?: any; sms_settings?: any } = { ...formData, email_settings: emailSettings, payment_settings: paymentSettings, sms_settings: smsSettings, reminder_settings: { ...reminderSettings, min_due_date: reminderSettings.min_due_date || null } }
    if (logoFile) payload.logo = logoFile

    if (isEditing) {
      updateMutation.mutate(payload)
    } else {
      createMutation.mutate(payload)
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
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-4">
          <Button
            variant="outline"
            onClick={() => navigate('/companies')}
            className="flex items-center"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            {t('common.back')}
          </Button>
          <div>
            <h1 className="text-2xl font-bold text-gray-900">
              {isEditing ? t('companies.editCompany') : t('companies.createCompany')}
            </h1>
            <p className="text-gray-600">
              {isEditing
                ? t('companies.editDescription')
                : t('companies.createDescription')
              }
            </p>
          </div>
        </div>
        {isEditing && (
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate(`/companies/${id}/pdf`)}
            className="flex items-center"
          >
            <FileText className="h-4 w-4 mr-2" />
            {t('companies.pdf.customize')}
          </Button>
        )}
      </div>

      {/* Form */}
      <form onSubmit={handleSubmit} className="space-y-6">
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.basicInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('companies.fields.name')}
                value={formData.name}
                onChange={(e) => handleInputChange('name', e.target.value)}
                error={errors.name}
                required
              />
              <Input
                label={t('companies.fields.legalName')}
                value={formData.legal_name}
                onChange={(e) => handleInputChange('legal_name', e.target.value)}
                error={errors.legal_name}
                required
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('companies.fields.description')}
              </label>
              <textarea
                value={formData.description}
                onChange={(e) => handleInputChange('description', e.target.value)}
                rows={3}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                placeholder={t('companies.placeholders.description')}
              />
            </div>

            {/* Logo */}
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('companies.fields.logo')}
              </label>
              <div className="flex items-center space-x-4">
                <div className="h-16 w-16 rounded-md border border-gray-200 bg-gray-50 flex items-center justify-center overflow-hidden">
                  {logoPreview ? (
                    <img src={logoPreview} alt="logo" className="h-full w-full object-contain" />
                  ) : (
                    <span className="text-xs text-gray-400">—</span>
                  )}
                </div>
                <label className="inline-flex items-center px-3 py-2 border border-gray-300 rounded-md text-sm font-medium text-gray-700 bg-white hover:bg-gray-50 cursor-pointer">
                  <Upload className="h-4 w-4 mr-2" />
                  {t('common.browse', 'Parcourir')}
                  <input type="file" accept="image/*" className="hidden" onChange={handleLogoChange} />
                </label>
                {logoFile && (
                  <button type="button" onClick={clearLogo} className="text-gray-400 hover:text-gray-600" title={t('common.cancel')}>
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Registration Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.registrationInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('companies.fields.registrationNumber')}
                value={formData.registration_number}
                onChange={(e) => handleInputChange('registration_number', e.target.value)}
                error={errors.registration_number}
                required
              />
              <Input
                label={t('companies.fields.taxId')}
                value={formData.tax_id}
                onChange={(e) => handleInputChange('tax_id', e.target.value)}
                error={errors.tax_id}
                required
              />
            </div>
          </div>
        </div>

        {/* Contact Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.contactInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('companies.fields.email')}
                type="email"
                value={formData.email}
                onChange={(e) => handleInputChange('email', e.target.value)}
                error={errors.email}
                required
              />
              <Input
                label={t('companies.fields.phone')}
                type="tel"
                value={formData.phone}
                onChange={(e) => handleInputChange('phone', e.target.value)}
                error={errors.phone}
                required
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('companies.fields.mobile')}
                type="tel"
                value={formData.mobile}
                onChange={(e) => handleInputChange('mobile', e.target.value)}
                error={errors.mobile}
              />
              <Input
                label={t('companies.fields.website')}
                type="url"
                value={formData.website}
                onChange={(e) => handleInputChange('website', e.target.value)}
                error={errors.website}
                placeholder="https://example.com"
              />
            </div>
          </div>
        </div>

        {/* Address Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.addressInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <Input
              label={t('companies.fields.street')}
              value={formData.street}
              onChange={(e) => handleInputChange('street', e.target.value)}
              error={errors.street}
            />

            <Input
              label={t('companies.fields.street2')}
              value={formData.street2}
              onChange={(e) => handleInputChange('street2', e.target.value)}
              error={errors.street2}
            />

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Input
                label={t('companies.fields.city')}
                value={formData.city}
                onChange={(e) => handleInputChange('city', e.target.value)}
                error={errors.city}
              />
              <Input
                label={t('companies.fields.zipCode')}
                value={formData.zip_code}
                onChange={(e) => handleInputChange('zip_code', e.target.value)}
                error={errors.zip_code}
              />
              <Input
                label={t('companies.fields.state')}
                value={formData.state}
                onChange={(e) => handleInputChange('state', e.target.value)}
                error={errors.state}
              />
            </div>
          </div>
        </div>

        {/* Business Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.businessInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('companies.fields.businessSector')}
                value={formData.business_sector}
                onChange={(e) => handleInputChange('business_sector', e.target.value)}
                error={errors.business_sector}
              />

              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('companies.fields.plan')}
                </label>
                <select
                  value={formData.plan}
                  onChange={(e) => handleInputChange('plan', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  {COMPANY_PLAN_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {t(`companies.plans.${option.value}`)}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('companies.fields.currency')}
                </label>
                <select
                  value={formData.default_currency ?? ''}
                  onChange={(e) => handleInputChange('default_currency', e.target.value ? Number(e.target.value) : undefined)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  <option value="">—</option>
                  {currencies.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.code} — {c.name} ({c.symbol})
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </div>

        {/* Profil fiscal — pilote le calendrier des échéances du tableau de bord */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.fiscalProfile.title')}</h3>
          </div>
          <div className="card-content space-y-4">
            <p className="text-sm text-gray-500">{t('companies.fiscalProfile.hint')}</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('companies.fiscalProfile.taxpayerType')}
                </label>
                <select
                  value={formData.taxpayer_type}
                  onChange={(e) => handleInputChange('taxpayer_type', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  <option value="morale">{t('companies.fiscalProfile.legalEntity')}</option>
                  <option value="physique">{t('companies.fiscalProfile.individual')}</option>
                </select>
                <p className="mt-1 text-xs text-gray-500">
                  {t('companies.fiscalProfile.taxpayerTypeHint')}
                </p>
              </div>

              <div className="space-y-3 md:pt-6">
                <label className="flex items-center gap-2 text-sm text-gray-700">
                  <input
                    type="checkbox"
                    checked={formData.is_vat_registered}
                    onChange={(e) => handleInputChange('is_vat_registered', e.target.checked)}
                    className="rounded border-gray-300 text-brand-600 focus:ring-brand-500"
                  />
                  {t('companies.fiscalProfile.vatRegistered')}
                </label>
                <label className="flex items-center gap-2 text-sm text-gray-700">
                  <input
                    type="checkbox"
                    checked={formData.has_employees}
                    onChange={(e) => handleInputChange('has_employees', e.target.checked)}
                    className="rounded border-gray-300 text-brand-600 focus:ring-brand-500"
                  />
                  {t('companies.fiscalProfile.hasEmployees')}
                </label>
              </div>
            </div>
          </div>
        </div>

        {/* Paramètres d'envoi email (factures / devis) */}
        <div className="card">
          <div className="card-header flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-lg font-medium">{t('companies.email.title')}</h3>
            {isEditing && (
              <div className="flex items-center gap-2">
                <input
                  type="email"
                  value={testEmailTo}
                  onChange={(e) => setTestEmailTo(e.target.value)}
                  placeholder={t('companies.email.testToPlaceholder')}
                  className="w-64 px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                />
                <Button type="button" variant="outline" onClick={handleEmailTest} disabled={testingEmail}>
                  {testingEmail ? t('common.loading') : t('companies.email.sendTest')}
                </Button>
              </div>
            )}
          </div>
          <div className="card-content space-y-4">
            <p className="text-sm text-gray-500">{t('companies.email.hint')}</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.email.method')}</label>
                <select
                  value={emailSettings.method}
                  onChange={(e) => setEmail('method', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  <option value="default">{t('companies.email.methodDefault')}</option>
                  <option value="smtp">{t('companies.email.methodSmtp')}</option>
                </select>
              </div>
              <Input
                label={t('companies.email.fromName')}
                value={emailSettings.from_name}
                onChange={(e) => setEmail('from_name', e.target.value)}
                placeholder={formData.legal_name || formData.name}
              />
            </div>
            <Input
              label={t('companies.email.fromEmail')}
              type="email"
              value={emailSettings.from_email}
              onChange={(e) => setEmail('from_email', e.target.value)}
              placeholder={formData.email}
            />
            {emailSettings.method === 'smtp' && (
              <div className="space-y-4 rounded-md border border-gray-200 p-4">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="md:col-span-2">
                    <Input
                      label={t('companies.email.smtpHost')}
                      value={emailSettings.smtp_host}
                      onChange={(e) => setEmail('smtp_host', e.target.value)}
                      placeholder="smtp.example.tn"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.email.smtpPort')}</label>
                    <input
                      type="number" min={1} max={65535}
                      value={emailSettings.smtp_port}
                      onChange={(e) => setEmail('smtp_port', e.target.value === '' ? '' : Number(e.target.value))}
                      className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <Input
                    label={t('companies.email.smtpUser')}
                    value={emailSettings.smtp_user}
                    onChange={(e) => setEmail('smtp_user', e.target.value)}
                  />
                  <Input
                    label={t('companies.email.smtpPassword')}
                    type="password"
                    value={emailSettings.smtp_password}
                    onChange={(e) => setEmail('smtp_password', e.target.value)}
                  />
                </div>
                <label className="flex items-center gap-2 text-sm text-gray-700">
                  <input type="checkbox" checked={!!emailSettings.smtp_use_tls} onChange={(e) => setEmail('smtp_use_tls', e.target.checked)} />
                  {t('companies.email.useTls')}
                </label>
              </div>
            )}
          </div>
        </div>

        {/* Paiement en ligne (portail client) */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.payment.title', 'Paiement en ligne (portail client)')}</h3>
          </div>
          <div className="card-content space-y-4">
            <p className="text-sm text-gray-500">
              {t('companies.payment.hint', "Avec un compte marchand Konnect ou Paymee, vos clients paient leurs factures par carte / e-DINAR depuis leur portail. Sans configuration, le bouton « Payer en ligne » n'apparaît pas.")}
            </p>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.payment.gateway', 'Passerelle')}</label>
                <select value={paymentSettings.gateway} onChange={(e) => setPayment('gateway', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg">
                  <option value="none">{t('companies.payment.none', 'Aucune (désactivé)')}</option>
                  <option value="konnect">Konnect</option>
                  <option value="paymee">Paymee</option>
                </select>
              </div>
              {paymentSettings.gateway !== 'none' && (
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.payment.apiKey', 'Clé API')}</label>
                  <input type="password" value={paymentSettings.api_key}
                    onChange={(e) => setPayment('api_key', e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg" />
                </div>
              )}
              {paymentSettings.gateway === 'konnect' && (
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.payment.walletId', 'Wallet ID (receveur)')}</label>
                  <input value={paymentSettings.wallet_id}
                    onChange={(e) => setPayment('wallet_id', e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg" />
                </div>
              )}
            </div>
            {paymentSettings.gateway !== 'none' && (
              <p className="text-xs text-gray-400">
                {t('companies.payment.webhookHint', 'Renseignez aussi PUBLIC_BACKEND_URL côté serveur pour que la confirmation de paiement (webhook) fonctionne.')}
              </p>
            )}
          </div>
        </div>

        {/* Relances SMS — MASQUÉ (WhatsApp suffit pour l'instant ; backend prêt, retirer `false &&` pour réactiver) */}
        {false && (
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.sms.title', 'Relances SMS')}</h3>
          </div>
          <div className="card-content space-y-4">
            <p className="text-sm text-gray-500">
              {t('companies.sms.hint', "Branchez la passerelle SMS de votre opérateur (Orange, WinSMS, TunisieSMS…) : collez son URL d'envoi avec {phone} et {message} comme variables. Le bouton « SMS » des factures impayées l'utilisera — envoi uniquement sur clic.")}
            </p>
            <label className="inline-flex items-center gap-2 text-sm">
              <input type="checkbox" checked={!!smsSettings.enabled}
                onChange={(e) => setSms('enabled', e.target.checked)} />
              {t('companies.sms.enable', 'Activer les relances SMS')}
            </label>
            {smsSettings.enabled && (
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <div className="md:col-span-3">
                  <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.sms.url', "URL d'envoi (gabarit)")}</label>
                  <input value={smsSettings.url} onChange={(e) => setSms('url', e.target.value)}
                    placeholder="https://api.operateur.tn/send?key=VOTRE_CLE&to={phone}&msg={message}"
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg font-mono text-xs" />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.sms.method', 'Méthode')}</label>
                  <select value={smsSettings.method} onChange={(e) => setSms('method', e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg">
                    <option value="GET">GET</option>
                    <option value="POST">POST</option>
                  </select>
                </div>
              </div>
            )}
          </div>
        </div>
        )}

        {/* Relances d'impayés */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.reminders.title')}</h3>
          </div>
          <div className="card-content space-y-4">
            <p className="text-sm text-gray-500">{t('companies.reminders.hint')}</p>
            <label className="flex items-center gap-2 text-sm font-medium text-gray-700">
              <input type="checkbox" checked={!!reminderSettings.enabled}
                onChange={(e) => {
                  setReminder('enabled', e.target.checked)
                  if (e.target.checked && !reminderSettings.min_due_date) {
                    setReminder('min_due_date', new Date().toISOString().slice(0, 10))
                  }
                }} />
              {t('companies.reminders.enable')}
            </label>
            {reminderSettings.enabled && (
              <div className="space-y-4 rounded-md border border-gray-200 p-4">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.reminders.days')}</label>
                    <input
                      value={(reminderSettings.days || []).join(', ')}
                      onChange={(e) => setReminder('days', e.target.value.split(',').map((v) => parseInt(v.trim(), 10)).filter((n) => n > 0))}
                      placeholder="7, 15, 30"
                      className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm"
                    />
                    <p className="mt-1 text-xs text-gray-400">{t('companies.reminders.daysHint')}</p>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.reminders.minDueDate')}</label>
                    <input type="date" value={reminderSettings.min_due_date || ''}
                      onChange={(e) => setReminder('min_due_date', e.target.value)}
                      className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm" />
                    <p className="mt-1 text-xs text-gray-400">{t('companies.reminders.minDueDateHint')}</p>
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">{t('companies.reminders.mode')}</label>
                  <select value={reminderSettings.mode} onChange={(e) => setReminder('mode', e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm">
                    <option value="all">{t('companies.reminders.modeAll')}</option>
                    <option value="selected">{t('companies.reminders.modeSelected')}</option>
                  </select>
                </div>
                {reminderSettings.mode === 'selected' && (
                  <div className="space-y-2">
                    <label className="block text-sm font-medium text-gray-700">{t('companies.reminders.clients')}</label>
                    <ContactSelect
                      value={null}
                      onChange={(contactId: any) => {
                        if (contactId && !reminderSettings.contact_ids.includes(contactId)) {
                          setReminder('contact_ids', [...reminderSettings.contact_ids, contactId])
                          apiService.get(`/contacts/${contactId}/`).then((c: any) =>
                            setReminderContacts((prev) => [...prev, { id: c.id, name: c.name }])).catch(() => {})
                        }
                      }}
                    />
                    <div className="flex flex-wrap gap-2">
                      {reminderContacts.filter((c) => reminderSettings.contact_ids.includes(c.id)).map((c) => (
                        <span key={c.id} className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-3 py-1 text-xs text-brand-700">
                          {c.name}
                          <button type="button" onClick={() => setReminder('contact_ids', reminderSettings.contact_ids.filter((id: number) => id !== c.id))}
                            className="hover:text-brand-800">×</button>
                        </span>
                      ))}
                      {reminderSettings.contact_ids.length === 0 && (
                        <span className="text-xs text-amber-600">{t('companies.reminders.noClients')}</span>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Bank details (shown on invoice / devis PDFs) */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('companies.bankInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('companies.fields.bankName')}
                value={formData.bank_name}
                onChange={(e) => handleInputChange('bank_name', e.target.value)}
                error={errors.bank_name}
              />
              <Input
                label={t('companies.fields.bankAgency')}
                value={formData.bank_agency}
                onChange={(e) => handleInputChange('bank_agency', e.target.value)}
                error={errors.bank_agency}
              />
            </div>
            <Input
              label={t('companies.fields.bankRib')}
              value={formData.bank_rib}
              onChange={(e) => handleInputChange('bank_rib', e.target.value)}
              error={errors.bank_rib}
            />
          </div>
        </div>

        {/* Form Actions */}
        <div className="flex items-center justify-end space-x-4 pt-6 border-t border-gray-200">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate('/companies')}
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

export default CompanyForm
