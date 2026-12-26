import React, { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { X, Plus } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { AccountingAccount, AccountingAccountFormData } from '../../../types/article'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

interface AccountingAccountModalProps {
  isOpen: boolean
  onClose: () => void
  onAccountCreated?: (account: AccountingAccount) => void
}

const AccountingAccountModal: React.FC<AccountingAccountModalProps> = ({ 
  isOpen, 
  onClose, 
  onAccountCreated 
}) => {
  const { t } = useTranslation()
  // Le formulaire écrit dans le plan comptable SCE — le seul depuis la fusion
  // des deux référentiels. « Produit » est proposé par défaut : c'est le compte
  // de vente qu'on rattache le plus souvent à une catégorie d'articles.
  const [formData, setFormData] = useState<AccountingAccountFormData>({
    code: '',
    name: '',
    statement: 'income',
    is_active: true,
  })

  // Où le compte apparaît dans les états financiers. La classe SCE, elle, se
  // déduit du premier chiffre du code côté serveur : la ressaisir serait une
  // occasion de se contredire.
  const statements = [
    { value: 'income', label: 'Produit (état de résultat)' },
    { value: 'expense', label: 'Charge (état de résultat)' },
    { value: 'asset', label: 'Actif (bilan)' },
    { value: 'liability', label: 'Passif (bilan)' },
    { value: 'equity', label: 'Capitaux propres (bilan)' },
  ]

  const createMutation = useMutation({
    mutationFn: (data: AccountingAccountFormData) => apiService.createAccountingAccount(data),
    onSuccess: (newAccount) => {
      toast.success(t('accountingAccounts.messages.createSuccess'))
      onAccountCreated?.(newAccount)
      handleReset()
      onClose()
    },
    onError: (error: any) => {
      console.error('Error creating accounting account:', error)
      toast.error(error.response?.data?.message || t('accountingAccounts.errors.createFailed'))
    },
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    createMutation.mutate(formData)
  }

  const handleReset = () => {
    setFormData({
      code: '',
      name: '',
      statement: 'income',
      is_active: true,
    })
  }

  const handleInputChange = (field: keyof AccountingAccountFormData, value: any) => {
    setFormData(prev => ({
      ...prev,
      [field]: value
    }))
  }

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-lg max-w-md w-full mx-4">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-gray-200">
          <h2 className="text-xl font-semibold text-gray-900">
            {t('accountingAccounts.newAccount')} - {t('categories.title')}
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
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                {t('accountingAccounts.fields.code')}
              </label>
              <Input
                type="text"
                value={formData.code}
                onChange={(e) => handleInputChange('code', e.target.value)}
                placeholder={t('accountingAccounts.placeholders.code')}
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                {t('accountingAccounts.fields.name')}
              </label>
              <Input
                type="text"
                value={formData.name}
                onChange={(e) => handleInputChange('name', e.target.value)}
                placeholder={t('accountingAccounts.placeholders.name')}
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                État financier
              </label>
              <select
                value={formData.statement}
                onChange={(e) => handleInputChange('statement', e.target.value)}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
              >
                {statements.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-xs text-gray-500">
                La classe comptable est déduite du premier chiffre du code.
              </p>
            </div>
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end space-x-3 mt-6 pt-6 border-t border-gray-200">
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
              disabled={createMutation.isPending}
              className="flex items-center space-x-2"
            >
              {createMutation.isPending ? (
                <LoadingSpinner size="sm" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              <span>{t('accountingAccounts.createAccount')}</span>
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default AccountingAccountModal