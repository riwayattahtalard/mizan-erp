// Company Types
export interface Company {
  id: number
  name: string
  legal_name: string
  description: string
  logo?: string
  registration_number: string
  tax_id: string
  street: string
  street2?: string
  city: string
  zip_code: string
  state: string
  country?: number
  phone: string
  mobile?: string
  email: string
  website?: string
  default_currency?: number
  fiscal_year_start: string
  business_sector?: string
  bank_name?: string
  bank_agency?: string
  bank_rib?: string
  plan: 'starter' | 'professional' | 'enterprise'
  plan_expires_at?: string
  is_active: boolean
  is_verified: boolean
  verified_at?: string
  created_at: string
  updated_at: string
  user_count?: number
  storage_usage?: number
  // Profil fiscal : pilote le calendrier des échéances légales.
  taxpayer_type?: 'morale' | 'physique'
  is_vat_registered?: boolean
  has_employees?: boolean
}

export interface CompanyFormData {
  name: string
  legal_name: string
  description?: string
  registration_number: string
  tax_id: string
  street: string
  street2?: string
  city: string
  zip_code: string
  state: string
  country?: number
  phone: string
  mobile?: string
  email: string
  website?: string
  business_sector?: string
  bank_name?: string
  bank_agency?: string
  bank_rib?: string
  plan: 'starter' | 'professional' | 'enterprise'
  default_currency?: number
  logo?: File | string | null
  taxpayer_type?: 'morale' | 'physique'
  is_vat_registered?: boolean
  has_employees?: boolean
}

export interface Currency {
  id: number
  code: string
  name: string
  symbol: string
}

// Constants
export const COMPANY_PLAN_OPTIONS = [
  { value: 'starter', label: 'Starter' },
  { value: 'professional', label: 'Professional' },
  { value: 'enterprise', label: 'Enterprise' },
] as const

