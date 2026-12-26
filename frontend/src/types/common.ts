// Common Types
export interface PaginatedResponse<T> {
  count: number
  next?: string
  previous?: string
  results: T[]
}

export interface ApiError {
  message: string
  field?: string
  code?: string
}

export interface Country {
  id: number
  name: string
  code: string
  flag?: string
}

export interface Currency {
  id: number
  name: string
  code: string
  symbol: string
}

export interface User {
  id: number
  username: string
  email: string
  first_name: string
  last_name: string
  full_name: string
  phone?: string
  avatar?: string
  is_active: boolean
  date_joined: string
}

// Form validation types
export interface FormErrors {
  [key: string]: string | string[]
}

export interface FormField {
  name: string
  label: string
  type: 'text' | 'email' | 'tel' | 'url' | 'number' | 'date' | 'datetime-local' | 'textarea' | 'select' | 'checkbox' | 'radio'
  required?: boolean
  placeholder?: string
  options?: { value: string | number; label: string }[]
  validation?: {
    min?: number
    max?: number
    minLength?: number
    maxLength?: number
    pattern?: string
    custom?: (value: any) => string | null
  }
}

// Table/List types
export interface TableColumn<T = any> {
  key: keyof T | string
  label: string
  sortable?: boolean
  width?: string
  render?: (value: any, record: T) => React.ReactNode
}

export interface TableProps<T = any> {
  data: T[]
  columns: TableColumn<T>[]
  loading?: boolean
  pagination?: {
    current: number
    pageSize: number
    total: number
    onChange: (page: number, pageSize: number) => void
  }
  onRowClick?: (record: T) => void
  selectedRows?: T[]
  onSelectionChange?: (selectedRows: T[]) => void
}

// Filter types
export interface FilterOption {
  value: string | number
  label: string
  count?: number
}

export interface FilterConfig {
  key: string
  label: string
  type: 'select' | 'multiselect' | 'date' | 'daterange' | 'text' | 'number'
  options?: FilterOption[]
  placeholder?: string
}

// Search and sort types
export interface SearchParams {
  search?: string
  ordering?: string
  page?: number
  page_size?: number
  [key: string]: any
}

export interface SortConfig {
  key: string
  direction: 'asc' | 'desc'
}

// Modal types
export interface ModalProps {
  isOpen: boolean
  onClose: () => void
  title: string
  children: React.ReactNode
  size?: 'sm' | 'md' | 'lg' | 'xl'
  showCloseButton?: boolean
}

// Notification types
export interface NotificationConfig {
  type: 'success' | 'error' | 'warning' | 'info'
  title: string
  message?: string
  duration?: number
  action?: {
    label: string
    onClick: () => void
  }
}

// Export types
export interface ExportConfig {
  format: 'csv' | 'excel' | 'pdf'
  fields?: string[]
  filters?: Record<string, any>
  filename?: string
}

// Import types
export interface ImportConfig {
  file: File
  mapping?: Record<string, string>
  skipFirstRow?: boolean
  validateOnly?: boolean
}

export interface ImportResult {
  success: boolean
  total_rows: number
  imported_rows: number
  errors: Array<{
    row: number
    field?: string
    message: string
  }>
}
