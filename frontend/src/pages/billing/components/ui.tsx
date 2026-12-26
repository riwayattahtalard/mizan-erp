import React from 'react'
import { NavLink } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  LayoutDashboard,
  FileText,
  ClipboardList,
  Wallet,
  Settings,
  Repeat,
  Truck,
  type LucideIcon,
} from 'lucide-react'

/**
 * Primitives de design partagées du module Facturation.
 * Objectif : un langage visuel cohérent (en-têtes, cartes de stats, badges,
 * sous-navigation, états vides) réutilisé par toutes les pages billing.
 */

// Palette d'accent -> classes Tailwind explicites (pas de concat dynamique,
// sinon Tailwind purge les classes au build).
type Accent = 'blue' | 'green' | 'orange' | 'red' | 'purple' | 'amber' | 'gray'

const accentChip: Record<Accent, string> = {
  blue: 'bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-400',
  green: 'bg-green-50 text-green-600 dark:bg-green-500/10 dark:text-green-400',
  orange: 'bg-orange-50 text-orange-600 dark:bg-orange-500/10 dark:text-orange-400',
  red: 'bg-red-50 text-red-600 dark:bg-red-500/10 dark:text-red-400',
  purple: 'bg-purple-50 text-purple-600 dark:bg-purple-500/10 dark:text-purple-400',
  amber: 'bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-400',
  gray: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300',
}

const accentBar: Record<Accent, string> = {
  blue: 'bg-brand-500',
  green: 'bg-green-500',
  orange: 'bg-orange-500',
  red: 'bg-red-500',
  purple: 'bg-purple-500',
  amber: 'bg-amber-500',
  gray: 'bg-gray-400',
}

/* ------------------------------------------------------------------ */
/* En-tête de page                                                     */
/* ------------------------------------------------------------------ */
export const PageHeader: React.FC<{
  icon: LucideIcon
  title: string
  subtitle?: string
  accent?: Accent
  actions?: React.ReactNode
}> = ({ icon: Icon, title, subtitle, accent = 'blue', actions }) => (
  <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
    <div className="flex items-center gap-3">
      <div className={`flex h-11 w-11 items-center justify-center rounded-xl ${accentChip[accent]}`}>
        <Icon className="h-6 w-6" />
      </div>
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-gray-900 dark:text-gray-100">{title}</h1>
        {subtitle && <p className="text-sm text-gray-500 dark:text-gray-400">{subtitle}</p>}
      </div>
    </div>
    {actions && <div className="flex items-center gap-2">{actions}</div>}
  </div>
)

/* ------------------------------------------------------------------ */
/* Carte de statistique                                                */
/* ------------------------------------------------------------------ */
export const StatCard: React.FC<{
  label: string
  value: React.ReactNode
  icon: LucideIcon
  accent?: Accent
  trend?: { value: number; label?: string }
  footer?: React.ReactNode
}> = ({ label, value, icon: Icon, accent = 'blue', trend, footer }) => (
  <div className="relative overflow-hidden rounded-xl border border-gray-200 bg-white p-5 shadow-sm transition-shadow hover:shadow-md dark:border-gray-700 dark:bg-gray-800">
    <span className={`absolute inset-y-0 left-0 w-1 ${accentBar[accent]}`} aria-hidden />
    <div className="flex items-start justify-between">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium text-gray-500 dark:text-gray-400">{label}</p>
        <p className="mt-1 text-2xl font-bold text-gray-900 dark:text-gray-100">{value}</p>
        {trend && (
          <p className={`mt-1 text-xs font-medium ${trend.value >= 0 ? 'text-green-600' : 'text-red-600'}`}>
            {trend.value >= 0 ? '▲' : '▼'} {Math.abs(trend.value)}% {trend.label}
          </p>
        )}
        {footer && <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">{footer}</div>}
      </div>
      <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${accentChip[accent]}`}>
        <Icon className="h-5 w-5" />
      </div>
    </div>
  </div>
)

/* ------------------------------------------------------------------ */
/* Sous-navigation du module                                           */
/* ------------------------------------------------------------------ */
export const BillingTabs: React.FC = () => {
  const { t } = useTranslation()
  const tabs: { to: string; label: string; icon: LucideIcon; end?: boolean }[] = [
    { to: '/billing', label: t('billing.nav.dashboard', 'Tableau de bord'), icon: LayoutDashboard, end: true },
    { to: '/billing/sales-orders', label: t('billing.nav.salesOrders', 'Devis'), icon: ClipboardList },
    { to: '/billing/invoices', label: t('billing.nav.invoices', 'Factures'), icon: FileText },
    { to: '/billing/recurring', label: t('billing.nav.recurring', 'Récurrentes'), icon: Repeat },
    { to: '/billing/delivery-notes', label: t('billing.nav.delivery', 'Bons de livraison'), icon: Truck },
    { to: '/billing/payments', label: t('billing.nav.payments', 'Paiements'), icon: Wallet },
    { to: '/billing/settings', label: t('billing.nav.settings', 'Paramètres'), icon: Settings },
  ]

  return (
    <div className="-mx-1 flex gap-1 overflow-x-auto border-b border-gray-200 pb-px dark:border-gray-700">
      {tabs.map((tab) => (
        <NavLink
          key={tab.to}
          to={tab.to}
          end={tab.end}
          className={({ isActive }) =>
            `flex shrink-0 items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium transition-colors ${
              isActive
                ? 'border-brand-600 text-brand-600 dark:border-brand-400 dark:text-brand-400'
                : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200'
            }`
          }
        >
          <tab.icon className="h-4 w-4" />
          {tab.label}
        </NavLink>
      ))}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Badge de statut                                                     */
/* ------------------------------------------------------------------ */
type BadgeTone = 'green' | 'blue' | 'amber' | 'red' | 'gray' | 'purple'

const badgeTone: Record<BadgeTone, string> = {
  green: 'bg-green-100 text-green-700 dark:bg-green-500/15 dark:text-green-400',
  blue: 'bg-brand-100 text-brand-700 dark:bg-brand-500/15 dark:text-brand-400',
  amber: 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-400',
  red: 'bg-red-100 text-red-700 dark:bg-red-500/15 dark:text-red-400',
  gray: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-300',
  purple: 'bg-purple-100 text-purple-700 dark:bg-purple-500/15 dark:text-purple-400',
}

const dotTone: Record<BadgeTone, string> = {
  green: 'bg-green-500',
  blue: 'bg-brand-500',
  amber: 'bg-amber-500',
  red: 'bg-red-500',
  gray: 'bg-gray-400',
  purple: 'bg-purple-500',
}

export const StatusBadge: React.FC<{ tone: BadgeTone; label: string }> = ({ tone, label }) => (
  <span
    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${badgeTone[tone]}`}
  >
    <span className={`h-1.5 w-1.5 rounded-full ${dotTone[tone]}`} aria-hidden />
    {label}
  </span>
)

// Correspondances statut -> tonalité, partagées entre les pages.
export const invoiceTone = (status: string): BadgeTone => {
  switch (status) {
    case 'paid':
      return 'green'
    case 'open':
    case 'sent':
      return 'blue'
    case 'partially_paid':
    case 'pending':
      return 'amber'
    case 'overdue':
      return 'red'
    default:
      return 'gray'
  }
}

export const paymentTone = (status: string): BadgeTone => {
  switch (status) {
    case 'completed':
      return 'green'
    case 'pending':
      return 'amber'
    case 'failed':
      return 'red'
    default:
      return 'gray'
  }
}

export const salesOrderTone = (status: string, isExpired?: boolean): BadgeTone => {
  if (isExpired) return 'red'
  switch (status) {
    case 'confirmed':
      return 'green'
    case 'sent':
      return 'blue'
    case 'converted':
      return 'purple'
    case 'cancelled':
      return 'red'
    default:
      return 'gray'
  }
}

/* ------------------------------------------------------------------ */
/* Barre de filtres (carte légère)                                     */
/* ------------------------------------------------------------------ */
export const FilterBar: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="rounded-xl border border-gray-200 bg-white p-3 shadow-sm dark:border-gray-700 dark:bg-gray-800">
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center">{children}</div>
  </div>
)

/* ------------------------------------------------------------------ */
/* Section de formulaire / fiche (carte avec en-tête à icône)          */
/* ------------------------------------------------------------------ */
export const FormSection: React.FC<{
  icon?: LucideIcon
  title: string
  description?: string
  accent?: Accent
  action?: React.ReactNode
  children: React.ReactNode
  className?: string
}> = ({ icon: Icon, title, description, accent = 'blue', action, children, className }) => (
  <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
    <div className="flex items-center justify-between gap-3 border-b border-gray-100 px-5 py-4 dark:border-gray-700">
      <div className="flex items-center gap-3">
        {Icon && (
          <div className={`flex h-9 w-9 items-center justify-center rounded-lg ${accentChip[accent]}`}>
            <Icon className="h-5 w-5" />
          </div>
        )}
        <div>
          <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{title}</h3>
          {description && <p className="text-xs text-gray-500 dark:text-gray-400">{description}</p>}
        </div>
      </div>
      {action}
    </div>
    <div className={className ?? 'p-5'}>{children}</div>
  </div>
)

/* ------------------------------------------------------------------ */
/* Barre d'action collante en bas de formulaire                        */
/* ------------------------------------------------------------------ */
export const StickyActions: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="sticky bottom-0 z-10 -mx-1 flex items-center justify-end gap-3 border-t border-gray-200 bg-white/80 px-1 py-3 backdrop-blur dark:border-gray-700 dark:bg-gray-900/80">
    {children}
  </div>
)

/* ------------------------------------------------------------------ */
/* État vide                                                           */
/* ------------------------------------------------------------------ */
export const EmptyState: React.FC<{
  icon: LucideIcon
  title: string
  description?: string
  action?: React.ReactNode
}> = ({ icon: Icon, title, description, action }) => (
  <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
    <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-gray-100 dark:bg-gray-700">
      <Icon className="h-7 w-7 text-gray-400" />
    </div>
    <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{title}</h3>
    {description && <p className="mt-1 max-w-sm text-sm text-gray-500 dark:text-gray-400">{description}</p>}
    {action && <div className="mt-5">{action}</div>}
  </div>
)