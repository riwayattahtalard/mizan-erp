// Site Types
export interface Site {
  id: number
  code: string
  designation: string
  description?: string
  contacts: number[]
  contacts_details?: Array<{
    id: number
    display_name: string
    email?: string
    phone?: string
    mobile?: string
    address?: string
    client_type?: string
  }>
  address?: string
  street?: string
  street2?: string
  city?: string
  zip_code?: string
  state?: string
  country?: number
  country_name?: string
  full_address?: string
  latitude?: number
  longitude?: number
  coordinates?: { lat: number; lng: number }
  phone?: string
  email?: string
  contact_person?: string
  site_type: 'office' | 'warehouse' | 'factory' | 'store' | 'other'
  category?: number
  category_name?: string
  opening_hours?: Record<string, any>
  capacity?: number
  area_sqm?: number
  unit_price_per_passage_per_month?: number
  monthly_rent?: number
  security_deposit?: number
  service_frequency?: string
  has_security: boolean
  has_parking: boolean
  has_wifi: boolean
  has_ac: boolean
  equipment_list: string[]
  assigned_user?: number
  assigned_user_name?: string
  status: 'active' | 'inactive' | 'maintenance' | 'closed' | 'pending'
  activation_date?: string
  deactivation_date?: string
  last_visit_date?: string
  next_visit_date?: string
  notes?: string
  internal_notes?: string
  is_open_now?: boolean
  monthly_revenue?: number
  visits_count?: number
  created_at: string
  updated_at: string
}

export interface SiteFormData {
  code: string
  designation: string
  description?: string
  contacts: number[]
  address?: string
  street?: string
  street2?: string
  city?: string
  zip_code?: string
  state?: string
  country?: number
  latitude?: number
  longitude?: number
  phone?: string
  email?: string
  contact_person?: string
  site_type: 'office' | 'warehouse' | 'factory' | 'store' | 'other'
  category?: number
  opening_hours?: Record<string, any>
  capacity?: number
  area_sqm?: number
  unit_price_per_passage_per_month?: number
  monthly_rent?: number
  security_deposit?: number
  service_frequency?: string
  has_security: boolean
  has_parking: boolean
  has_wifi: boolean
  has_ac: boolean
  equipment_list: string[]
  assigned_user?: number
  status: 'active' | 'inactive' | 'maintenance' | 'closed' | 'pending'
  activation_date?: string
  deactivation_date?: string
  next_visit_date?: string
  notes?: string
  internal_notes?: string
  /** Valeurs des champs ajoutés par la société (apps.customfields). */
  custom_data?: Record<string, any>
}

export interface SiteCategory {
  id: number
  name: string
  description?: string
  color?: string
  created_at: string
  updated_at: string
}

export interface SiteVisit {
  id: number
  site: number
  site_name?: string
  visit_type: string
  title: string
  description?: string
  planned_date: string
  planned_start_time?: string
  planned_end_time?: string
  actual_start_time?: string
  actual_end_time?: string
  status: 'planned' | 'in_progress' | 'completed' | 'cancelled' | 'rescheduled'
  assigned_to?: number
  assigned_to_name?: string
  team_members?: string[]
  site_contact_person?: string
  work_completed?: string
  issues_found?: string
  recommendations?: string
  quality_rating?: number
  client_satisfaction?: number
  requires_follow_up: boolean
  follow_up_date?: string
  follow_up_notes?: string
  duration?: number
  planned_duration?: number
  is_overdue?: boolean
  created_at: string
  updated_at: string
}

// Constants
export const SITE_TYPE_OPTIONS = [
  { value: 'office', label: 'Office' },
  { value: 'warehouse', label: 'Warehouse' },
  { value: 'factory', label: 'Factory' },
  { value: 'store', label: 'Store' },
  { value: 'other', label: 'Other' },
] as const

export const SITE_STATUS_OPTIONS = [
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
  { value: 'maintenance', label: 'Under Maintenance' },
  { value: 'closed', label: 'Closed' },
  { value: 'pending', label: 'Pending Activation' },
] as const

export const VISIT_STATUS_OPTIONS = [
  { value: 'planned', label: 'Planned' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'completed', label: 'Completed' },
  { value: 'cancelled', label: 'Cancelled' },
  { value: 'rescheduled', label: 'Rescheduled' },
] as const

export const QUALITY_RATING_OPTIONS = [
  { value: 1, label: 'Poor' },
  { value: 2, label: 'Fair' },
  { value: 3, label: 'Good' },
  { value: 4, label: 'Very Good' },
  { value: 5, label: 'Excellent' },
] as const
