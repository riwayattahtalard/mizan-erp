import React, { useEffect, useState, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Building2, Check, ChevronDown, Loader2, Search } from 'lucide-react'
import toast from 'react-hot-toast'

import { useAppSelector, useAppDispatch } from '../../store'
import { setCurrentCompany } from '../../store/slices/companySlice'
import apiService from '../../services/api'
import { useCompanyLogo } from '../../hooks/useCompanyLogo'

const CompanySwitcher: React.FC = () => {
  const { t } = useTranslation()
  const dispatch = useAppDispatch()
  const queryClient = useQueryClient()
  const { currentCompany } = useAppSelector((state) => state.company)
  const { user } = useAppSelector((state) => state.auth)
  const [isOpen, setIsOpen] = useState(false)
  const logoUrl = useCompanyLogo()
  const [recherche, setRecherche] = useState('')
  const dropdownRef = useRef<HTMLDivElement>(null)

  // Get user's companies. getCompanies() returns a paginated payload
  // ({ results: [...] }); unwrap it to the array the component expects.
  const { data: companiesData, isLoading: companiesLoading, error: companiesError } = useQuery({
    queryKey: ['companies'],
    queryFn: () => apiService.getCompanies({ page_size: 100 }),
    enabled: !!user,
    staleTime: 5 * 60 * 1000, // 5 minutes
    retry: 2,
  })
  const companies: any[] = Array.isArray(companiesData)
    ? companiesData
    : (companiesData?.results ?? [])

  // Set initial company if not set
  useEffect(() => {
    if (companies.length > 0 && !currentCompany) {
      // Try to get from localStorage first
      const savedCompanyId = localStorage.getItem('currentCompanyId')
      if (savedCompanyId) {
        const savedCompany = companies.find((c: any) => c.id === parseInt(savedCompanyId))
        if (savedCompany) {
          dispatch(setCurrentCompany(savedCompany))
          return
        }
      }

      // Otherwise, set to user's default company or first available
      const defaultCompany = companies.find((c: any) => c.id === user?.defaultCompanyId) || companies[0]
      if (defaultCompany) {
        dispatch(setCurrentCompany(defaultCompany))
      }
    }
  }, [companies, currentCompany, dispatch, user?.defaultCompanyId])

  // Handle click outside to close dropdown
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }

    document.addEventListener('mousedown', handleClickOutside)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
    }
  }, [])

  // Switch company mutation
  const switchCompanyMutation = useMutation({
    mutationFn: (companyId: number) => apiService.switchCompany(companyId),
    onSuccess: (data) => {
      const newCompany = data.company || companies.find((c: any) => c.id === data.companyId)
      if (newCompany) {
        dispatch(setCurrentCompany(newCompany))
        toast.success(t('companies.switchCompany'))
        // Invalidate all queries to refetch with new company context
        queryClient.invalidateQueries()
      }
    },
    onError: (error: any) => {
      const errorMessage = error.response?.data?.detail ||
                          error.response?.data?.message ||
                          t('errors.generic')
      toast.error(errorMessage)
      console.error('Company switch error:', error)
    },
  })

  const handleCompanySwitch = (companyId: number) => {
    if (companyId !== currentCompany?.id) {
      switchCompanyMutation.mutate(companyId)
      setIsOpen(false)
      setRecherche('')
    }
  }

  /**
   * Dossiers filtrés. Un cabinet en gère quarante : une liste déroulante
   * brute oblige à parcourir l'écran entier à chaque bascule, et c'est le
   * genre de frottement qui fait garder l'ancien logiciel.
   */
  const filtrees = React.useMemo(() => {
    const terme = recherche.trim().toLowerCase()
    if (!terme) return companies
    return companies.filter((c: any) =>
      String(c.name || '').toLowerCase().includes(terme)
      || String(c.registration_number || c.registrationNumber || '')
        .toLowerCase().includes(terme)
      || String(c.tax_id || '').toLowerCase().includes(terme))
  }, [companies, recherche])

  // Show loading state
  if (companiesLoading) {
    return (
      <div className="flex items-center space-x-2 px-3 py-2 rounded-md text-sm font-medium text-gray-400">
        <Loader2 className="h-4 w-4 animate-spin" />
        <span className="hidden sm:block">{t('common.loading')}</span>
      </div>
    )
  }

  // Show error state
  if (companiesError) {
    return (
      <div className="flex items-center space-x-2 px-3 py-2 rounded-md text-sm font-medium text-red-500">
        <Building2 className="h-4 w-4" />
        <span className="hidden sm:block">{t('errors.loadFailed')}</span>
      </div>
    )
  }

  // Don't show if no companies
  if (!companies.length) {
    return null
  }

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center space-x-2 px-3 py-2 rounded-md text-sm font-medium text-gray-700 hover:text-gray-900 hover:bg-gray-100 transition-colors disabled:opacity-50 disabled:cursor-not-allowed border border-gray-200"
        disabled={switchCompanyMutation.isPending}
        title={currentCompany?.name || t('companies.selectCompany')}
      >
        {logoUrl ? (
          <img src={logoUrl} alt="" className="h-5 w-5 rounded object-contain" />
        ) : (
          <Building2 className="h-4 w-4 text-brand-600" />
        )}
        <span className="block max-w-32 truncate">
          {currentCompany?.name || t('companies.selectCompany')}
        </span>
        {switchCompanyMutation.isPending ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : (
          <ChevronDown className={`h-4 w-4 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
        )}
      </button>

      {isOpen && (
        <div className="absolute right-0 mt-2 w-72 bg-white rounded-md shadow-lg ring-1 ring-black ring-opacity-5 z-50">
        <div className="py-1">
          {/* Le champ de recherche n'apparaît qu'au-delà de six dossiers :
              en dessous, il ajoute un geste sans rien faire gagner. */}
          {companies.length > 6 && (
            <div className="relative border-b border-gray-100 px-3 py-2">
              <Search className="absolute left-5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
              <input
                autoFocus
                className="w-full rounded-md border border-gray-200 py-1.5 pl-7 pr-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
                placeholder="Rechercher un dossier…"
                value={recherche}
                onChange={(e) => setRecherche(e.target.value)}
                onKeyDown={(e) => {
                  // Entrée bascule directement quand un seul dossier reste :
                  // c'est le geste attendu après avoir tapé trois lettres.
                  if (e.key === 'Enter' && filtrees.length === 1) {
                    handleCompanySwitch(filtrees[0].id)
                  }
                  if (e.key === 'Escape') { setIsOpen(false); setRecherche('') }
                }}
              />
            </div>
          )}
          <div className="px-4 py-2 text-xs font-medium text-gray-500 uppercase tracking-wider">
            {recherche
              ? `${filtrees.length} dossier(s)`
              : t('companies.currentCompany')}
          </div>
          <div className="max-h-80 overflow-y-auto">
          {filtrees.map((company: any) => (
            <button
              key={company.id}
              onClick={() => handleCompanySwitch(company.id)}
              disabled={switchCompanyMutation.isPending}
              className={`flex items-center justify-between w-full px-4 py-2 text-sm text-left hover:bg-gray-100 transition-colors ${
                currentCompany?.id === company.id ? 'bg-brand-50 text-brand-700' : 'text-gray-700'
              } ${switchCompanyMutation.isPending ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
              <div className="flex items-center space-x-3">
                <div className="flex-shrink-0">
                  <div className="w-6 h-6 bg-gray-200 rounded flex items-center justify-center">
                    <Building2 className="h-3 w-3 text-gray-600" />
                  </div>
                </div>
                <div className="flex-1 min-w-0">
                  <div className="font-medium truncate">{company.name}</div>
                  {company.registrationNumber && (
                    <div className="text-xs text-gray-500 truncate">
                      {company.registrationNumber}
                    </div>
                  )}
                </div>
              </div>
              {currentCompany?.id === company.id && (
                <Check className="h-4 w-4 text-brand-600" />
              )}
            </button>
          ))}
          {filtrees.length === 0 && (
            <p className="px-4 py-3 text-sm text-gray-500">Aucun dossier ne correspond.</p>
          )}
          </div>
        </div>
        </div>
      )}
    </div>
  )
}

export default CompanySwitcher
