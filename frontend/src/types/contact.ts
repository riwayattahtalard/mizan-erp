// Contact Types
export interface Contact {
  id: number
  name: string
  company_name?: string
  display_name: string
  is_company: boolean
  active: boolean
  contact_person_name?: string
  contact_person_title?: string
  contact_person_email?: string
  contact_person_phone?: string
  street?: string
  street2?: string
  city?: string
  zip_code?: string
  state?: string
  country?: number
  country_name?: string
  phone?: string
  mobile?: string
  fax?: string
  email?: string
  website?: string
  linkedin_url?: string
  facebook_url?: string
  twitter_handle?: string
  
  // Tunisian-specific fields
  client_type?: 'particulier' | 'societe'
  cin_number?: string
  cin_issue_date?: string
  cin_document?: File | string
  sales_team?: string
  company?: number  // Company ID when contact type is company
  is_customer: boolean
  is_supplier: boolean
  is_partner: boolean
  category?: number
  category_name?: string
  tags: number[]
  tags_display?: string[]
  customer_code?: string
  supplier_code?: string
  credit_limit?: number
  payment_terms?: string
  parent?: number
  commercial_partner?: number
  assigned_user?: number
  assigned_user_name?: string
  industry?: string
  employee_count?: number
  annual_revenue?: number
  language: string
  preferred_contact_method: 'email' | 'phone' | 'mail' | 'sms'
  status: 'customer' | 'occasional' | 'terminated' | 'inactive' | 'archived'
  first_contact_date?: string
  last_contact_date?: string
  next_action_date?: string
  notes?: string
  internal_notes?: string
  full_address?: string
  sites_count?: number
  contracts_count?: number
  conventions?: ConventionData[]
  /** Valeurs des champs ajoutés par la société (apps.customfields). */
  custom_data?: Record<string, any>
  created_at: string
  updated_at: string
}

export interface ContactFormData {
  name: string
  company_name?: string
  is_company: boolean
  contact_person_name?: string
  contact_person_title?: string
  contact_person_email?: string
  contact_person_phone?: string
  street?: string
  street2?: string
  city?: string
  zip_code?: string
  state?: string
  country?: number
  phone?: string
  mobile?: string
  fax?: string
  email?: string
  website?: string
  linkedin_url?: string
  facebook_url?: string
  twitter_handle?: string
  
  // Tunisian-specific fields
  client_type?: 'particulier' | 'societe'
  cin_number?: string
  cin_issue_date?: string
  cin_document?: File | string
  sales_team?: string
  company?: number  // Company ID when contact type is company
  is_customer: boolean
  is_supplier: boolean
  is_partner: boolean
  category?: number
  tags: number[]
  customer_code?: string
  supplier_code?: string
  credit_limit?: number
  payment_terms?: string
  parent?: number
  commercial_partner?: number
  assigned_user?: number
  industry?: string
  employee_count?: number
  annual_revenue?: number
  language: string
  preferred_contact_method: 'email' | 'phone' | 'mail' | 'sms'
  status: 'customer' | 'occasional' | 'terminated' | 'inactive' | 'archived'
  first_contact_date?: string
  last_contact_date?: string
  next_action_date?: string
  notes?: string
  internal_notes?: string
  
  // Conventions
  conventions?: ConventionData[]
  /** Valeurs des champs ajoutés par la société (apps.customfields). */
  custom_data?: Record<string, any>
}

export interface ConventionData {
  id?: string | number
  date_convention?: string
  date_start?: string // Du
  date_end?: string   // Au
  article?: number    // Article ID
  article_name?: string // Article name from backend
  january: number
  february: number
  march: number
  april: number
  may: number
  june: number
  july: number
  august: number
  september: number
  october: number
  november: number
  december: number
}

export interface ContactCategory {
  id: number
  name: string
  description?: string
  color?: string
  created_at: string
  updated_at: string
}

export interface ContactTag {
  id: number
  name: string
  color?: string
  created_at: string
  updated_at: string
}

// Constants
export const CONTACT_STATUS_OPTIONS = [
  { value: 'customer', label: 'Customer' },
  { value: 'occasional', label: 'Occasional customer' },
  { value: 'terminated', label: 'Terminated customer' },
  { value: 'inactive', label: 'Inactive' },
  { value: 'archived', label: 'Archived' },
] as const

// Couleur du badge de statut : actif = vert, ponctuel = bleu, résilié = rouge
export const CONTACT_STATUS_BADGE: Record<string, string> = {
  customer: 'bg-green-100 text-green-800 dark:bg-green-900/35 dark:text-green-300',
  occasional: 'bg-blue-100 text-blue-800 dark:bg-blue-900/35 dark:text-blue-300',
  terminated: 'bg-red-100 text-red-800 dark:bg-red-900/35 dark:text-red-300',
}
export const contactStatusBadge = (status?: string) =>
  CONTACT_STATUS_BADGE[status || ''] || 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300'

export const PREFERRED_CONTACT_METHOD_OPTIONS = [
  { value: 'email', label: 'Email' },
  { value: 'phone', label: 'Phone' },
  { value: 'mail', label: 'Mail' },
  { value: 'sms', label: 'SMS' },
] as const

export const LANGUAGE_OPTIONS = [
  { value: 'fr_FR', label: 'Français' },
  { value: 'en_US', label: 'English' },
  { value: 'ar_TN', label: 'العربية' },
] as const
