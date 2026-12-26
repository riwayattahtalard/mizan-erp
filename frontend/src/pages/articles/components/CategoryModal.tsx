import React, { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { X, Plus } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { Category, CategoryFormData, AccountingAccount } from '../../../types/article'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import AccountingAccountModal from './AccountingAccountModal'
import { useAppSelector } from '../../../store'
import { hasModule } from '../../../config/modules'


// Classes du plan comptable SCE attendues pour chaque imputation. On propose
// d'abord les comptes de la bonne classe — 111 comptes en liste plate sont
// inutilisables — sans jamais interdire le reste : un plan comptable réel
// contient toujours des cas que la règle générale n'a pas prévus.
const CLASSES_SUGGEREES: Record<string, number[]> = {
  income: [7],            // produits
  expense: [6],           // charges
  stock_input: [3, 6],    // stocks et variations de stocks
  stock_output: [3, 6],
  stock_valuation: [3],
}

const renderAccountOptions = (accounts: any[], field: string) => {
  const classes = CLASSES_SUGGEREES[field] ?? []
  const suggeres = accounts.filter((a: any) => classes.includes(Number(a.account_class)))
  const autres = accounts.filter((a: any) => !classes.includes(Number(a.account_class)))
  const option = (a: any) => (
    <option key={a.id} value={a.id}>
      {a.code} - {a.name}
    </option>
  )
  return (
    <>
      {suggeres.length > 0 && (
        <optgroup label="Comptes habituels">{suggeres.map(option)}</optgroup>
      )}
      {autres.length > 0 && (
        <optgroup label="Tout le plan comptable">{autres.map(option)}</optgroup>
      )}
    </>
  )
}

interface CategoryModalProps {
  isOpen: boolean
  onClose: () => void
  onCategoryCreated?: (category: Category) => void
}

const CategoryModal: React.FC<CategoryModalProps> = ({ 
  isOpen, 
  onClose, 
  onCategoryCreated 
}) => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  // Le plan comptable se lit depuis les articles, mais seul le comptable y
  // ajoute un compte (l'API réserve l'écriture à la section Comptabilité).
  const user = useAppSelector((state) => state.auth.user)
  const canCreateAccount = hasModule(user as any, 'accounting')
  // Champ d'imputation depuis lequel le modal « nouveau compte » a été ouvert :
  // le compte créé s'y range aussitôt, sans avoir à le rechercher dans la liste.
  const [champAImputer, setChampAImputer] = useState<string | null>(null)
  const [formData, setFormData] = useState<CategoryFormData>({
    name: '',
    parent_category: undefined,
    force_removal_strategy: 'FIFO',
    costing_method: 'standard',
    inventory_valuation: 'manual',
  })

  // Fetch categories for parent selection
  const { data: categoriesData } = useQuery({
    queryKey: ['categories'],
    queryFn: () => apiService.getCategories(),
    enabled: isOpen,
  })

  // Fetch accounting accounts for category setup
  const { data: accountsData, refetch: refetchAccounts } = useQuery({
    queryKey: ['accountingAccounts'],
    queryFn: () => apiService.getAccountingAccounts(),
    enabled: isOpen,
    staleTime: 0, // Always refetch when needed
    refetchOnMount: true,
  })

  const categories = categoriesData?.results || []
  const accounts = accountsData?.results || []
  
  const createMutation = useMutation({
    mutationFn: (data: CategoryFormData) => apiService.createCategory(data),
    onSuccess: (newCategory) => {
      queryClient.invalidateQueries({ queryKey: ['categories'] })
      toast.success(t('categories.messages.createSuccess'))
      onCategoryCreated?.(newCategory)
      handleReset()
      onClose()
    },
    onError: (error: any) => {
      console.error('Error creating category:', error)
      toast.error(error.response?.data?.message || t('categories.errors.createFailed'))
    },
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    createMutation.mutate(formData)
  }

  const handleReset = () => {
    setFormData({
      name: '',
      parent_category: undefined,
      force_removal_strategy: 'FIFO',
      costing_method: 'standard',
      inventory_valuation: 'manual',
    })
  }

  const handleInputChange = (field: keyof CategoryFormData, value: any) => {
    setFormData(prev => ({
      ...prev,
      [field]: value
    }))
  }

  const handleAccountCreated = async (newAccount: AccountingAccount) => {
    try {
      await refetchAccounts()
      if (champAImputer && newAccount?.id) {
        handleInputChange(champAImputer as keyof CategoryFormData, newAccount.id)
      }
    } catch (error) {
      console.error('Erreur lors du rafraîchissement du plan comptable :', error)
    }
  }

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-lg max-w-4xl w-full mx-4 max-h-[90vh] overflow-y-auto">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-gray-200">
          <h2 className="text-xl font-semibold text-gray-900">
            {t('categories.newCategory')}
          </h2>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-gray-600 transition-colors"
          >
            <X className="h-6 w-6" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="p-6">
          <div className="space-y-6">
            {/* Basic Information */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('categories.basicInfo')}
              </h3>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.name')} *
                  </label>
                  <Input
                    type="text"
                    value={formData.name}
                    onChange={(e) => handleInputChange('name', e.target.value)}
                    required
                    placeholder={t('categories.placeholders.name')}
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.parentCategory')}
                  </label>
                  <select
                    value={formData.parent_category || ''}
                    onChange={(e) => handleInputChange('parent_category', e.target.value ? parseInt(e.target.value) : undefined)}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                  >
                    <option value="">{t('categories.rootCategory')}</option>
                    {categories.map((category: Category) => (
                      <option key={category.id} value={category.id}>
                        {category.full_path}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>

            {/* Inventory Settings */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('categories.inventorySettings')}
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.forceRemovalStrategy')}
                  </label>
                  <select
                    value={formData.force_removal_strategy}
                    onChange={(e) => handleInputChange('force_removal_strategy', e.target.value as 'FIFO' | 'LIFO')}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                  >
                    <option value="FIFO">{t('categories.removalStrategies.FIFO')}</option>
                    <option value="LIFO">{t('categories.removalStrategies.LIFO')}</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.costingMethod')}
                  </label>
                  <select
                    value={formData.costing_method}
                    onChange={(e) => handleInputChange('costing_method', e.target.value as 'standard' | 'fifo' | 'avco')}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                  >
                    <option value="standard">Standard</option>
                    <option value="fifo">FIFO</option>
                    <option value="avco">{t('categories.costingMethods.avco')}</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.inventoryValuation')}
                  </label>
                  <select
                    value={formData.inventory_valuation}
                    onChange={(e) => handleInputChange('inventory_valuation', e.target.value as 'manual' | 'automated')}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                  >
                    <option value="manual">Manuel</option>
                    <option value="automated">{t('categories.inventoryValuation.automated')}</option>
                  </select>
                </div>
              </div>
            </div>

            {/* Accounting Accounts */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('categories.accountingAccounts')} ({t('common.optional')})
              </h3>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.incomeAccount')}
                  </label>
                  <div className="flex items-center space-x-2">
                    <select
                      value={formData.income_account || ''}
                      onChange={(e) => handleInputChange('income_account', e.target.value ? parseInt(e.target.value) : undefined)}
                      className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    >
                      <option value="">{t('accountingAccounts.placeholders.selectAccount')}</option>
                      {renderAccountOptions(accounts, 'income')}
                    </select>
                    {canCreateAccount && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setChampAImputer('income_account')}
                        className="flex items-center space-x-1 flex-shrink-0 px-3"
                        title={t('accountingAccounts.newAccount')}
                      >
                        <Plus className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.expenseAccount')}
                  </label>
                  <div className="flex items-center space-x-2">
                    <select
                      value={formData.expense_account || ''}
                      onChange={(e) => handleInputChange('expense_account', e.target.value ? parseInt(e.target.value) : undefined)}
                      className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    >
                      <option value="">{t('accountingAccounts.placeholders.selectAccount')}</option>
                      {renderAccountOptions(accounts, 'expense')}
                    </select>
                    {canCreateAccount && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setChampAImputer('expense_account')}
                        className="flex items-center space-x-1 flex-shrink-0 px-3"
                        title={t('accountingAccounts.newAccount')}
                      >
                        <Plus className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.stockInputAccount')}
                  </label>
                  <div className="flex items-center space-x-2">
                    <select
                      value={formData.stock_input_account || ''}
                      onChange={(e) => handleInputChange('stock_input_account', e.target.value ? parseInt(e.target.value) : undefined)}
                      className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    >
                      <option value="">{t('accountingAccounts.placeholders.selectAccount')}</option>
                      {renderAccountOptions(accounts, 'stock_input')}
                    </select>
                    {canCreateAccount && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setChampAImputer('stock_input_account')}
                        className="flex items-center space-x-1 flex-shrink-0 px-3"
                        title={t('accountingAccounts.newAccount')}
                      >
                        <Plus className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('categories.fields.stockOutputAccount')}
                  </label>
                  <div className="flex items-center space-x-2">
                    <select
                      value={formData.stock_output_account || ''}
                      onChange={(e) => handleInputChange('stock_output_account', e.target.value ? parseInt(e.target.value) : undefined)}
                      className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    >
                      <option value="">{t('accountingAccounts.placeholders.selectAccount')}</option>
                      {renderAccountOptions(accounts, 'stock_output')}
                    </select>
                    {canCreateAccount && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setChampAImputer('stock_output_account')}
                        className="flex items-center space-x-1 flex-shrink-0 px-3"
                        title={t('accountingAccounts.newAccount')}
                      >
                        <Plus className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end space-x-3 mt-8 pt-6 border-t border-gray-200">
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              disabled={createMutation.isPending}
            >
              {t('common.cancel')}
            </Button>
            <Button
              type="submit"
              disabled={createMutation.isPending || !formData.name.trim()}
              className="flex items-center space-x-2"
            >
              {createMutation.isPending ? (
                <LoadingSpinner size="sm" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              <span>{t('categories.createCategory')}</span>
            </Button>
          </div>
        </form>
      </div>

      {/* Accounting Account Modal */}
      <AccountingAccountModal
        isOpen={champAImputer !== null}
        onClose={() => setChampAImputer(null)}
        onAccountCreated={handleAccountCreated}
      />
    </div>
  )
}

export default CategoryModal