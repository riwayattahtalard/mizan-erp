export interface UserProfile {
  id: number
  username: string
  email: string
  first_name: string
  last_name: string
  full_name: string
  phone: string
  avatar: string | null
  avatar_url: string | null
  profile_visibility: 'public' | 'company' | 'private'
}

export interface UserSettings {
  language: 'fr_FR' | 'en_US' | 'ar_TN'
  timezone: string
  theme: 'light' | 'dark' | 'auto'
  email_notifications: boolean
  push_notifications: boolean
  profile_visibility: 'public' | 'company' | 'private'
}

export interface User extends UserProfile {
  default_company: number | null
  is_active: boolean
  date_joined: string
  // `null` tant que le compte ne s'est jamais connecté.
  last_login: string | null
  company_roles: CompanyRole[]
}

export interface CompanyRole {
  id: number
  user: number
  user_name: string
  company: number
  company_name: string
  role: 'super_admin' | 'company_admin' | 'manager' | 'user' | 'viewer'
  role_display: string
  can_create_contacts: boolean
  can_edit_contacts: boolean
  can_delete_contacts: boolean
  can_manage_users: boolean
  can_view_financials: boolean
  can_export_data: boolean
  can_manage_sites: boolean
  can_manage_contracts: boolean
  can_manage_company_settings: boolean
  can_see_all_contacts: boolean
  can_assign_contacts: boolean
  is_active: boolean
  invited_at: string
  activated_at: string | null
}

export interface ProfileFormData {
  first_name: string
  last_name: string
  email: string
  phone: string
  profile_visibility: 'public' | 'company' | 'private'
}

export interface SettingsFormData {
  language: 'fr_FR' | 'en_US' | 'ar_TN'
  timezone: string
  theme: 'light' | 'dark' | 'auto'
  email_notifications: boolean
  push_notifications: boolean
  profile_visibility: 'public' | 'company' | 'private'
}

export const LANGUAGE_OPTIONS = [
  { value: 'fr_FR', label: 'Français' },
  { value: 'en_US', label: 'English' },
  { value: 'ar_TN', label: 'العربية' },
] as const

export const THEME_OPTIONS = [
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
  { value: 'auto', label: 'Auto' },
] as const

export const PROFILE_VISIBILITY_OPTIONS = [
  { value: 'public', label: 'Public' },
  { value: 'company', label: 'Company Only' },
  { value: 'private', label: 'Private' },
] as const

export const TIMEZONE_OPTIONS = [
  { value: 'Africa/Tunis', label: 'Tunisia (GMT+1)' },
  { value: 'Europe/Paris', label: 'Paris (GMT+1)' },
  { value: 'Europe/London', label: 'London (GMT+0)' },
  { value: 'America/New_York', label: 'New York (GMT-5)' },
  { value: 'America/Los_Angeles', label: 'Los Angeles (GMT-8)' },
  { value: 'Asia/Tokyo', label: 'Tokyo (GMT+9)' },
  { value: 'Asia/Shanghai', label: 'Shanghai (GMT+8)' },
  { value: 'Australia/Sydney', label: 'Sydney (GMT+11)' },
] as const

// User Management Types
export interface UserFormData {
  username: string
  email: string
  first_name: string
  last_name: string
  phone?: string
  region?: string
  city?: string
  is_active: boolean
  is_staff: boolean
  is_superuser: boolean
  password?: string
  confirm_password?: string
}

export interface UserGroup {
  id: number
  name: string
  permissions: number[]
}

export interface Permission {
  id: number
  name: string
  content_type: number
  codename: string
}

export const USER_STATUS_OPTIONS = [
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
  { value: 'pending', label: 'Pending' },
  { value: 'suspended', label: 'Suspended' },
] as const

export const USER_ROLE_OPTIONS = [
  { value: 'user', label: 'User' },
  { value: 'staff', label: 'Staff' },
  { value: 'admin', label: 'Administrator' },
  { value: 'superuser', label: 'Super Administrator' },
] as const
