import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams, useLocation } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Save, ArrowLeft, Plus, Trash2 } from 'lucide-react'

import { 
  ContactFormData, 
  ConventionData,
  CONTACT_STATUS_OPTIONS, 
  PREFERRED_CONTACT_METHOD_OPTIONS,
} from '../../../types/contact'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import ContactDocuments from './ContactDocuments'
import CustomFieldInputs from '../../../components/customfields/CustomFieldInputs'
import { contactSection } from '../section'

const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'] as const
type Month = typeof MONTHS[number]

type MonthlyValues = Record<Month, number>

// A convention = shared dates + monthly visit counts (passages/month) + a list
// of articles used by default. Each article is persisted on the backend as its
// own Convention record sharing the same dates and monthly values.
interface ConventionArticle {
  id: string
  article?: number
}

interface ConventionGroup extends MonthlyValues {
  id: string
  date_convention?: string
  date_start?: string
  date_end?: string
  articles: ConventionArticle[]
}

const uid = () => Math.random().toString(36).substr(2, 9)

const zeroMonths = (): MonthlyValues =>
  MONTHS.reduce((acc, m) => ({ ...acc, [m]: 0 }), {} as MonthlyValues)

const emptyArticle = (): ConventionArticle => ({ id: uid(), article: undefined })

// Build grouped conventions (by shared dates) from the flat backend list.
// Monthly values are taken from the first record of each group; the others
// carry the same values (one record per article).
const groupConventions = (conventions: ConventionData[]): ConventionGroup[] => {
  const groups: ConventionGroup[] = []
  for (const conv of conventions) {
    const key = `${conv.date_convention || ''}|${conv.date_start || ''}|${conv.date_end || ''}`
    let group = groups.find(g => `${g.date_convention || ''}|${g.date_start || ''}|${g.date_end || ''}` === key)
    if (!group) {
      group = {
        id: uid(),
        date_convention: conv.date_convention || '',
        date_start: conv.date_start || '',
        date_end: conv.date_end || '',
        ...MONTHS.reduce((acc, m) => ({ ...acc, [m]: conv[m] || 0 }), {} as MonthlyValues),
        articles: [],
      }
      groups.push(group)
    }
    if (conv.article) {
      group.articles.push({ id: uid(), article: conv.article })
    }
  }
  // Ensure every group has at least one (empty) article row to edit
  groups.forEach(g => { if (g.articles.length === 0) g.articles.push(emptyArticle()) })
  return groups
}

// Flatten grouped conventions back into the flat list the backend expects:
// one record per selected article, each carrying the shared dates and monthly
// values. If a group has no article, a single record still keeps the monthly values.
const flattenConventionGroups = (groups: ConventionGroup[]): ConventionData[] =>
  groups.flatMap(group => {
    const months = MONTHS.reduce((acc, m) => ({ ...acc, [m]: group[m] }), {} as MonthlyValues)
    const dates = {
      date_convention: group.date_convention || null,
      date_start: group.date_start || null,
      date_end: group.date_end || null,
    }
    const selected = group.articles.filter(a => a.article)
    if (selected.length === 0) {
      // Drop fully empty conventions (no article and no monthly values)
      if (!MONTHS.some(m => group[m] > 0)) return []
      return [{ ...dates, article: undefined, ...months } as unknown as ConventionData]
    }
    return selected.map(a => ({ ...dates, article: a.article, ...months } as unknown as ConventionData))
  })


const ContactForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const isEditing = Boolean(id)

  // Le type (entreprise vs personne) est déterminé par la route :
  //  /entreprises -> is_company=true (société cliente, avec matricule fiscal)
  //  /contacts    -> is_company=false (personne, rattachée à une entreprise)
  const location = useLocation()
  const { section, basePath } = contactSection(location.pathname)
  const isCompanyRoute = section === 'company'

  const [formData, setFormData] = useState<ContactFormData>({
    name: '',
    company_name: '',
    is_company: isCompanyRoute,
    contact_person_name: '',
    contact_person_title: '',
    contact_person_email: '',
    contact_person_phone: '',
    street: '',
    street2: '',
    city: '',
    zip_code: '',
    state: '',
    country: undefined,
    phone: '',
    mobile: '',
    fax: '',
    email: '',
    website: '',
    linkedin_url: '',
    facebook_url: '',
    twitter_handle: '',
    is_customer: false,
    is_supplier: false,
    is_partner: false,
    category: undefined,
    tags: [],
    customer_code: '',
    supplier_code: '',
    credit_limit: undefined,
    payment_terms: '',
    parent: undefined,
    commercial_partner: undefined,
    assigned_user: undefined,
    industry: '',
    employee_count: undefined,
    annual_revenue: undefined,
    language: 'fr_FR',
    preferred_contact_method: 'email',
    status: 'customer',
    first_contact_date: '',
    last_contact_date: '',
    next_action_date: '',
    notes: '',
    internal_notes: '',
    // Tunisian-specific fields
    client_type: isCompanyRoute ? 'societe' : 'particulier',
    cin_number: '',
    cin_issue_date: '',
    cin_document: undefined,
    sales_team: '',
    company: undefined,
    // Conventions
    conventions: [],
    // Champs ajoutés par la société — rendus par CustomFieldInputs.
    custom_data: {}
  })

  const [errors, setErrors] = useState<Record<string, string>>({})
  const [conventionGroups, setConventionGroups] = useState<ConventionGroup[]>([])

  // Données fiscales (matricule) — entreprises et personnes physiques commerçantes
  const emptyFiscal = {
    unique_identifier: '', control_key: '', tva_code: '',
    category_code: '', establishment_number: '', commerce_register: '',
  }
  const [fiscalData, setFiscalData] = useState({ ...emptyFiscal })

  // Contrats à joindre lors de la création (avant que le contact ait un id).
  const [stagedFiles, setStagedFiles] = useState<File[]>([])
  const setF = (k: keyof typeof emptyFiscal, v: string) =>
    setFiscalData(prev => ({ ...prev, [k]: v }))
  const fullMatricule =
    (fiscalData.unique_identifier || '') +
    (fiscalData.control_key || '').toUpperCase() +
    (fiscalData.tva_code || '').toUpperCase() +
    (fiscalData.category_code || '').toUpperCase() +
    (fiscalData.establishment_number || '')

  // Fetch contact data for editing
  const { data: contact, isLoading } = useQuery({
    queryKey: ['contact', id],
    queryFn: () => apiService.getContact(Number(id)),
    enabled: isEditing,
  })

  // Client companies (Entreprises = contacts with is_company=true) — used as the
  // "Entreprise" of an individual contact, whose address is inherited.
  const { data: entreprisesData } = useQuery({
    queryKey: ['entreprises-options'],
    queryFn: () => apiService.getContacts({ is_company: true, page_size: 1000 }),
  })
  const entreprises = entreprisesData?.results || []

  // Fetch articles for conventions
  const { data: articlesData } = useQuery({
    queryKey: ['articles', { page_size: 1000 }],
    queryFn: () => apiService.getArticles({ page_size: 1000 }),
  })

  const articles = articlesData?.results || []

  // Update form data when contact data is loaded
  useEffect(() => {
    if (contact) {
      setFormData({
        name: contact.name || '',
        company_name: contact.company_name || '',
        is_company: contact.is_company || false,
        contact_person_name: contact.contact_person_name || '',
        contact_person_title: contact.contact_person_title || '',
        contact_person_email: contact.contact_person_email || '',
        contact_person_phone: contact.contact_person_phone || '',
        street: contact.street || '',
        street2: contact.street2 || '',
        city: contact.city || '',
        zip_code: contact.zip_code || '',
        state: contact.state || '',
        country: contact.country,
        phone: contact.phone || '',
        mobile: contact.mobile || '',
        fax: contact.fax || '',
        email: contact.email || '',
        website: contact.website || '',
        linkedin_url: contact.linkedin_url || '',
        facebook_url: contact.facebook_url || '',
        twitter_handle: contact.twitter_handle || '',
        is_customer: contact.is_customer || false,
        is_supplier: contact.is_supplier || false,
        is_partner: contact.is_partner || false,
        category: contact.category,
        tags: contact.tags || [],
        customer_code: contact.customer_code || '',
        supplier_code: contact.supplier_code || '',
        credit_limit: contact.credit_limit,
        payment_terms: contact.payment_terms || '',
        parent: contact.parent,
        commercial_partner: contact.commercial_partner,
        assigned_user: contact.assigned_user,
        industry: contact.industry || '',
        employee_count: contact.employee_count,
        annual_revenue: contact.annual_revenue,
        language: contact.language || 'fr_FR',
        preferred_contact_method: contact.preferred_contact_method || 'email',
        status: contact.status || 'customer',
        first_contact_date: contact.first_contact_date || '',
        last_contact_date: contact.last_contact_date || '',
        next_action_date: contact.next_action_date || '',
        notes: contact.notes || '',
        internal_notes: contact.internal_notes || '',
        // Tunisian-specific fields
        client_type: contact.client_type || 'particulier',
        cin_number: contact.cin_number || '',
        cin_issue_date: contact.cin_issue_date || '',
        cin_document: contact.cin_document || undefined,
        sales_team: contact.sales_team || '',
        company: contact.company,
        // Conventions
        conventions: contact.conventions || [],
        custom_data: (contact as any).custom_data || {}
      })
      setConventionGroups(groupConventions(contact.conventions || []))
      const fd: any = contact.fiscal_data || {}
      setFiscalData({
        unique_identifier: fd.unique_identifier || '',
        control_key: fd.control_key || '',
        tva_code: fd.tva_code || '',
        category_code: fd.category_code || '',
        establishment_number: fd.establishment_number || '',
        commerce_register: fd.commerce_register || '',
      })
    }
  }, [contact])

  // Create mutation
  const createMutation = useMutation({
    mutationFn: (data: ContactFormData) => apiService.createContact(data),
    onSuccess: async (created: any) => {
      // Upload des contrats joints au nouveau contact.
      if (created?.id && stagedFiles.length > 0) {
        try {
          for (const file of stagedFiles) {
            await apiService.uploadContactDocument(created.id, file, 'contract')
          }
        } catch {
          toast.error(t('contacts.docUploadFailed'))
        }
      }
      queryClient.invalidateQueries({ queryKey: ['contacts'] })
      toast.success(t('contacts.messages.createSuccess'))
      navigate(basePath)
    },
    onError: (error: any) => {
      console.error('Error creating contact:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      
      // Check for unique email constraint error
      const errorMessage = error.response?.data?.message || error.message || ''
      if (errorMessage.includes('UNIQUE constraint failed') && errorMessage.includes('email')) {
        toast.error(t('contacts.errors.emailAlreadyExists'))
      } else if (error.response?.data?.email) {
        toast.error(t('contacts.errors.emailAlreadyExists'))
      } else {
        toast.error(error.response?.data?.message || t('contacts.errors.createFailed'))
      }
    }
  })

  // Update mutation
  const updateMutation = useMutation({
    mutationFn: (data: ContactFormData) => apiService.updateContact(Number(id), data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['contacts'] })
      queryClient.invalidateQueries({ queryKey: ['contact', id] })
      toast.success(t('contacts.messages.updateSuccess'))
      navigate(basePath)
    },
    onError: (error: any) => {
      console.error('Error updating contact:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      
      // Check for unique email constraint error
      const errorMessage = error.response?.data?.message || error.message || ''
      if (errorMessage.includes('UNIQUE constraint failed') && errorMessage.includes('email')) {
        toast.error(t('contacts.errors.emailAlreadyExists'))
      } else if (error.response?.data?.email) {
        toast.error(t('contacts.errors.emailAlreadyExists'))
      } else {
        toast.error(error.response?.data?.message || t('contacts.errors.updateFailed'))
      }
    }
  })

  const handleInputChange = (field: keyof ContactFormData, value: any) => {
    setFormData(prev => ({ ...prev, [field]: value }))
    // Clear error when user starts typing
    if (errors[field]) {
      setErrors(prev => ({ ...prev, [field]: '' }))
    }
  }

  // For an individual contact: pick the Entreprise they belong to (parent) and
  // inherit its address.
  const handleEntrepriseSelection = (entrepriseId: number | undefined) => {
    if (!entrepriseId) {
      setFormData(prev => ({ ...prev, parent: undefined }))
      return
    }
    const ent: any = entreprises.find((e: any) => e.id === entrepriseId)
    setFormData(prev => ({
      ...prev,
      parent: entrepriseId,
      // Contact Name par défaut = nom de l'entreprise (modifiable ensuite)
      name: prev.name?.trim() ? prev.name : (ent?.name || ''),
      company_name: ent?.name || prev.company_name,
      street: ent?.street || prev.street,
      street2: ent?.street2 || prev.street2,
      city: ent?.city || prev.city,
      zip_code: ent?.zip_code || prev.zip_code,
      state: ent?.state || prev.state,
      country: ent?.country ?? prev.country,
    }))
  }

  // Convention handlers (a convention = shared dates + monthly visit counts + a list of articles)
  const addConventionGroup = () => {
    setConventionGroups(prev => [
      ...prev,
      { id: uid(), date_convention: '', date_start: '', date_end: '', ...zeroMonths(), articles: [emptyArticle()] },
    ])
  }

  const removeConventionGroup = (groupId: string) => {
    setConventionGroups(prev => prev.filter(g => g.id !== groupId))
  }

  const updateConventionGroupDate = (
    groupId: string,
    field: 'date_convention' | 'date_start' | 'date_end',
    value: string
  ) => {
    setConventionGroups(prev =>
      prev.map(g => (g.id === groupId ? { ...g, [field]: value } : g))
    )
  }

  const updateConventionGroupMonth = (groupId: string, month: Month, value: number) => {
    setConventionGroups(prev =>
      prev.map(g => (g.id === groupId ? { ...g, [month]: value } : g))
    )
  }

  const addConventionArticle = (groupId: string) => {
    setConventionGroups(prev =>
      prev.map(g => (g.id === groupId ? { ...g, articles: [...g.articles, emptyArticle()] } : g))
    )
  }

  const removeConventionArticle = (groupId: string, articleId: string) => {
    setConventionGroups(prev =>
      prev.map(g =>
        g.id === groupId ? { ...g, articles: g.articles.filter(a => a.id !== articleId) } : g
      )
    )
  }

  const updateConventionArticle = (groupId: string, articleId: string, value: number | undefined) => {
    setConventionGroups(prev =>
      prev.map(g =>
        g.id === groupId
          ? { ...g, articles: g.articles.map(a => (a.id === articleId ? { ...a, article: value } : a)) }
          : g
      )
    )
  }

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {}

    if (!formData.name.trim()) {
      newErrors.name = t('contacts.validation.nameRequired')
    }
    
    if (formData.email && !/\S+@\S+\.\S+/.test(formData.email)) {
      newErrors.email = t('contacts.validation.emailInvalid')
    }

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    
    if (!validateForm()) {
      return
    }

    // Remove the company field from form data as it's only used for auto-fill
    // The backend handles company assignment automatically based on user context
    const { company, ...submitData } = formData

    // Convert empty date strings to null to avoid validation errors
    const cleanedData = {
      ...submitData,
      cin_issue_date: submitData.cin_issue_date || null,
      first_contact_date: submitData.first_contact_date || null,
      last_contact_date: submitData.last_contact_date || null,
      next_action_date: submitData.next_action_date || null,
      // Flatten grouped conventions into the flat list the backend expects
      conventions: flattenConventionGroups(conventionGroups),
      // Données fiscales (matricule) — entreprises ET personnes physiques
      // commerçantes. Le backend supprime l'enregistrement si le matricule est vide.
      fiscal_data: fiscalData,
    }

    if (isEditing) {
      updateMutation.mutate(cleanedData as any)
    } else {
      createMutation.mutate(cleanedData as any)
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
          onClick={() => navigate(basePath)}
          className="flex items-center"
        >
          <ArrowLeft className="h-4 w-4 mr-2" />
          {t('common.back')}
        </Button>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            {isCompanyRoute
              ? (isEditing ? "Modifier l'entreprise" : 'Nouvelle entreprise')
              : section === 'individual'
                ? (isEditing ? 'Modifier le particulier' : 'Nouveau particulier')
                : (isEditing ? t('contacts.editContact') : t('contacts.createContact'))}
          </h1>
          <p className="text-gray-600">
            {isEditing 
              ? t('contacts.editDescription') 
              : t('contacts.createDescription')
            }
          </p>
        </div>
      </div>

      {/* Form */}
      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Le type (entreprise / personne) est déterminé par la page courante */}

        {/* Basic Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.basicInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={formData.is_company ? t('contacts.fields.companyName') : t('contacts.fields.name')}
                value={formData.name}
                onChange={(e) => handleInputChange('name', e.target.value)}
                error={errors.name}
                required
              />
              
              
              {/* Entreprise (for individuals) — address is inherited from it */}
              {!formData.is_company && (
                <div className="md:col-span-2">
                  <label className="label">{t('contacts.parentCompany')}</label>
                  <select
                    value={formData.parent ? String(formData.parent) : ''}
                    onChange={(e) => handleEntrepriseSelection(e.target.value ? Number(e.target.value) : undefined)}
                    className="input"
                  >
                    <option value="">{t('contacts.noneOption')}</option>
                    {entreprises.map((e: any) => (
                      <option key={e.id} value={String(e.id)}>{e.name}</option>
                    ))}
                  </select>
                  <p className="text-xs text-gray-400 mt-1">{t('contacts.addressFromCompany')}</p>
                </div>
              )}

              {/* Sales Team */}
              <Input
                label={t('contacts.fields.salesTeam')}
                value={formData.sales_team}
                onChange={(e) => handleInputChange('sales_team', e.target.value)}
                placeholder="e.g., Tunisie"
              />
            </div>
            
            {formData.is_company && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <Input
                  label={t('contacts.fields.contactPersonName')}
                  value={formData.contact_person_name}
                  onChange={(e) => handleInputChange('contact_person_name', e.target.value)}
                  error={errors.contact_person_name}
                />
                <Input
                  label={t('contacts.fields.contactPersonTitle')}
                  value={formData.contact_person_title}
                  onChange={(e) => handleInputChange('contact_person_title', e.target.value)}
                  error={errors.contact_person_title}
                />
              </div>
            )}
            
            {/* CIN Information (for individuals/particuliers) */}
            {!formData.is_company && formData.client_type === 'particulier' && (
              <div className="border-t pt-4">
                <h4 className="text-md font-medium mb-4">{t('contacts.fields.cinNumber')} Information</h4>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <Input
                    label={t('contacts.fields.cinNumber')}
                    value={formData.cin_number}
                    onChange={(e) => handleInputChange('cin_number', e.target.value)}
                    placeholder="12345678"
                    maxLength={8}
                  />
                  <Input
                    label={t('contacts.fields.cinIssueDate')}
                    type="date"
                    value={formData.cin_issue_date}
                    onChange={(e) => handleInputChange('cin_issue_date', e.target.value)}
                  />
                </div>
                <div className="mt-4">
                  <label className="label">
                    {t('contacts.fields.uploadCinDocument')}
                  </label>
                  <input
                    type="file"
                    accept="image/*,.pdf"
                    onChange={(e) => {
                      const file = e.target.files?.[0]
                      if (file) {
                        handleInputChange('cin_document', file)
                      }
                    }}
                    className="input"
                  />
                  <p className="text-xs text-gray-500 mt-1">
                    Formats supportés: JPG, PNG, PDF (max 5MB)
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Contact Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.contactInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('contacts.fields.email')}
                type="email"
                value={formData.email}
                onChange={(e) => handleInputChange('email', e.target.value)}
                error={errors.email}
              />
              <Input
                label={t('contacts.fields.phone')}
                type="tel"
                value={formData.phone}
                onChange={(e) => handleInputChange('phone', e.target.value)}
                error={errors.phone}
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('contacts.fields.mobile')}
                type="tel"
                value={formData.mobile}
                onChange={(e) => handleInputChange('mobile', e.target.value)}
                error={errors.mobile}
              />
              <Input
                label={t('contacts.fields.website')}
                type="url"
                value={formData.website}
                onChange={(e) => handleInputChange('website', e.target.value)}
                error={errors.website}
                placeholder="https://example.com"
              />
            </div>
          </div>
        </div>

        {/* Données fiscales (matricule) — entreprises ET personnes physiques
            exerçant une activité commerciale (entreprise individuelle / patente) */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.fiscal.title')}</h3>
          </div>
          <div className="card-content space-y-4">
            {!formData.is_company && (
              <p className="text-xs text-gray-500">
                {t('contacts.fiscal.optionalHint')}
              </p>
            )}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <Input
                  label={t('contacts.fiscal.uniqueId')}
                  value={fiscalData.unique_identifier}
                  onChange={(e) => setF('unique_identifier', e.target.value)}
                  placeholder="789012"
                />
                <Input
                  label={t('contacts.fiscal.controlKey')}
                  value={fiscalData.control_key}
                  onChange={(e) => setF('control_key', e.target.value)}
                  placeholder="H"
                  maxLength={1}
                />
                <Input
                  label={t('contacts.fiscal.tvaCode')}
                  value={fiscalData.tva_code}
                  onChange={(e) => setF('tva_code', e.target.value)}
                  placeholder="A"
                  maxLength={1}
                />
                <Input
                  label={t('contacts.fiscal.categoryCode')}
                  value={fiscalData.category_code}
                  onChange={(e) => setF('category_code', e.target.value)}
                  placeholder="M"
                  maxLength={1}
                />
                <Input
                  label={t('contacts.fiscal.establishmentNumber')}
                  value={fiscalData.establishment_number}
                  onChange={(e) => setF('establishment_number', e.target.value)}
                  placeholder="000"
                />
                <Input
                  label={t('contacts.fiscal.commerceRegister')}
                  value={fiscalData.commerce_register}
                  onChange={(e) => setF('commerce_register', e.target.value)}
                />
              </div>
            <p className="text-xs text-gray-500">
              {t('contacts.fiscal.fullMatricule')} <span className="font-mono">{fullMatricule || '—'}</span>
            </p>
          </div>
        </div>

        {/* Address Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.addressInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <Input
              label={t('contacts.fields.street')}
              value={formData.street}
              onChange={(e) => handleInputChange('street', e.target.value)}
              error={errors.street}
            />

            <Input
              label={t('contacts.fields.street2')}
              value={formData.street2}
              onChange={(e) => handleInputChange('street2', e.target.value)}
              error={errors.street2}
            />

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Input
                label={t('contacts.fields.city')}
                value={formData.city}
                onChange={(e) => handleInputChange('city', e.target.value)}
                error={errors.city}
              />
              <Input
                label={t('contacts.fields.zipCode')}
                value={formData.zip_code}
                onChange={(e) => handleInputChange('zip_code', e.target.value)}
                error={errors.zip_code}
              />
              <Input
                label={t('contacts.fields.state')}
                value={formData.state}
                onChange={(e) => handleInputChange('state', e.target.value)}
                error={errors.state}
              />
            </div>
          </div>
        </div>

        {/* Business Classification */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.businessClassification')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="flex items-center space-x-6">
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.is_customer}
                  onChange={(e) => handleInputChange('is_customer', e.target.checked)}
                  className="mr-2"
                />
                {t('contacts.classification.customer')}
              </label>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.is_supplier}
                  onChange={(e) => handleInputChange('is_supplier', e.target.checked)}
                  className="mr-2"
                />
                {t('contacts.classification.supplier')}
              </label>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={formData.is_partner}
                  onChange={(e) => handleInputChange('is_partner', e.target.checked)}
                  className="mr-2"
                />
                {t('contacts.classification.partner')}
              </label>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Compte client auxiliaire (4111…) : attribué automatiquement à la
                  création d'un client si on le laisse vide ; modifiable. */}
              {formData.is_customer && (
                <div className="md:col-span-2">
                  <label className="block text-sm font-medium text-gray-700 mb-1">
                    {t('contacts.fields.customerCode')}
                  </label>
                  <input
                    type="text"
                    value={formData.customer_code}
                    onChange={(e) => handleInputChange('customer_code', e.target.value)}
                    placeholder={t('contacts.fields.customerCodeAuto')}
                    className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                  />
                </div>
              )}
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.status')}
                </label>
                <select
                  value={formData.status}
                  onChange={(e) => handleInputChange('status', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  {CONTACT_STATUS_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {t(`contacts.status.${option.value}`)}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  {t('contacts.fields.preferredContactMethod')}
                </label>
                <select
                  value={formData.preferred_contact_method}
                  onChange={(e) => handleInputChange('preferred_contact_method', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                >
                  {PREFERRED_CONTACT_METHOD_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {t(`contacts.contactMethod.${option.value}`)}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </div>

        {/* Conventions */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.conventions.title')}</h3>
          </div>
          <div className="card-content space-y-6">
            {/* Conventions List */}
            {conventionGroups.map((group) => (
              <div key={group.id} className="border rounded-lg p-4 bg-gray-50">
                {/* Group header with delete */}
                <div className="flex justify-end mb-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => removeConventionGroup(group.id)}
                    className="text-red-600 hover:text-red-700"
                  >
                    <Trash2 className="h-4 w-4 mr-1" />
                    {t('common.delete')}
                  </Button>
                </div>

                {/* Shared dates */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-4">
                  <Input
                    label={t('contacts.conventions.dateConvention')}
                    type="date"
                    value={group.date_convention || ''}
                    onChange={(e) => updateConventionGroupDate(group.id, 'date_convention', e.target.value)}
                  />
                  <Input
                    label={t('contacts.conventions.dateStart')}
                    type="date"
                    value={group.date_start || ''}
                    onChange={(e) => updateConventionGroupDate(group.id, 'date_start', e.target.value)}
                  />
                  <Input
                    label={t('contacts.conventions.dateEnd')}
                    type="date"
                    value={group.date_end || ''}
                    onChange={(e) => updateConventionGroupDate(group.id, 'date_end', e.target.value)}
                  />
                </div>

                {/* Monthly visit counts (passages/month) — once per convention */}
                <div className="mb-4">
                  <h4 className="font-medium text-gray-900 mb-2">{t('contacts.conventions.monthlyValues')}</h4>
                  <div className="overflow-x-auto">
                    <table className="min-w-full border border-gray-300">
                      <thead>
                        <tr className="bg-gray-100">
                          {MONTHS.map((month) => (
                            <th key={month} className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase tracking-wider border-r border-gray-300">
                              {t(`contacts.conventions.months.${month}`)}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        <tr className="bg-white">
                          {MONTHS.map((month) => (
                            <td key={month} className="px-3 py-2 border-r border-gray-300">
                              <input
                                type="number"
                                min="0"
                                step="1"
                                value={group[month] || ''}
                                placeholder="0"
                                onChange={(e) => updateConventionGroupMonth(group.id, month, parseInt(e.target.value) || 0)}
                                className="w-full px-2 py-1 text-sm border border-gray-300 rounded focus:outline-none focus:ring-1 focus:ring-brand-500 focus:border-brand-500"
                              />
                            </td>
                          ))}
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Articles used by default in this convention */}
                <div className="space-y-3">
                  <h4 className="font-medium text-gray-900">{t('contacts.conventions.article')}</h4>
                  {group.articles.map((art) => (
                    <div key={art.id} className="flex items-end space-x-4">
                      <div className="flex-1">
                        <select
                          value={art.article || ''}
                          onChange={(e) => updateConventionArticle(group.id, art.id, e.target.value ? Number(e.target.value) : undefined)}
                          className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                        >
                          <option value="">{t('contacts.conventions.selectArticle')}</option>
                          {articles.map((article: any) => (
                            <option key={article.id} value={article.id}>
                              {article.name}
                            </option>
                          ))}
                        </select>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => removeConventionArticle(group.id, art.id)}
                        disabled={group.articles.length === 1}
                        className="text-red-600 hover:text-red-700"
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  ))}

                  {/* Add an article to this convention */}
                  <div className="flex items-center space-x-3">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => addConventionArticle(group.id)}
                      className="flex items-center"
                    >
                      <Plus className="h-4 w-4 mr-1" />
                      {t('contacts.conventions.addArticle')}
                    </Button>
                    <button
                      type="button"
                      onClick={() => navigate('/articles/new')}
                      className="text-sm text-brand-600 hover:underline"
                    >
                      {t('contacts.conventions.createNewArticle')}
                    </button>
                  </div>
                </div>
              </div>
            ))}

            {/* Add Convention Button */}
            <div className="flex justify-center">
              <Button
                type="button"
                variant="outline"
                onClick={addConventionGroup}
                className="flex items-center"
              >
                <Plus className="h-4 w-4 mr-2" />
                {t('contacts.conventions.addElement')}
              </Button>
            </div>
          </div>
        </div>

        {/* Notes */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('contacts.notes')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('contacts.fields.notes')}
              </label>
              <textarea
                value={formData.notes}
                onChange={(e) => handleInputChange('notes', e.target.value)}
                rows={3}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                placeholder={t('contacts.placeholders.notes')}
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {t('contacts.fields.internalNotes')}
              </label>
              <textarea
                value={formData.internal_notes}
                onChange={(e) => handleInputChange('internal_notes', e.target.value)}
                rows={3}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500"
                placeholder={t('contacts.placeholders.internalNotes')}
              />
            </div>
          </div>
        </div>

        {/* Contrats & documents */}
        {isEditing && id ? (
          <ContactDocuments contactId={Number(id)} />
        ) : (
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium">Contrats & documents</h3>
            </div>
            <div className="card-content space-y-3">
              <p className="text-sm text-gray-500">
                Joignez le contrat scanné (PDF, Word, image). Il sera enregistré avec le contact.
              </p>
              <input
                type="file"
                multiple
                accept=".pdf,.doc,.docx,image/*"
                onChange={(e) => {
                  const files = e.target.files ? Array.from(e.target.files) : []
                  setStagedFiles(prev => [...prev, ...files])
                  e.target.value = ''
                }}
                className="input"
              />
              {stagedFiles.length > 0 && (
                <ul className="divide-y divide-gray-100 border border-gray-200 rounded-lg">
                  {stagedFiles.map((f, i) => (
                    <li key={i} className="flex items-center justify-between px-3 py-2 text-sm">
                      <span className="truncate">{f.name}</span>
                      <button
                        type="button"
                        onClick={() => setStagedFiles(prev => prev.filter((_, j) => j !== i))}
                        className="text-gray-400 hover:text-red-600 ml-3"
                      >
                        Retirer
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {/* Champs ajoutés par la société. Ne rend rien si aucun n'est défini,
            ce qui permet de le poser dans tous les formulaires sans les alourdir
            pour les sociétés qui n'en utilisent pas. */}
        <CustomFieldInputs
          card
          target="contacts.contact"
          value={formData.custom_data || {}}
          onChange={(valeurs) => handleInputChange('custom_data', valeurs)}
          disabled={isSubmitting}
          title={t('contacts.customFields', 'Informations complémentaires')}
        />

        {/* Form Actions */}
        <div className="flex items-center justify-end space-x-4 pt-6 border-t border-gray-200">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate(basePath)}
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

export default ContactForm
