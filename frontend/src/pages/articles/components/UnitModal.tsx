import React, { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { X, Plus } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { Unit, UnitFormData } from '../../../types/article'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

interface UnitModalProps {
  isOpen: boolean
  onClose: () => void
  onUnitCreated?: (unit: Unit) => void
}

const UnitModal: React.FC<UnitModalProps> = ({ 
  isOpen, 
  onClose, 
  onUnitCreated 
}) => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [formData, setFormData] = useState<UnitFormData>({
    name: '',
    category: '',
    type: '',
  })

  const createMutation = useMutation({
    mutationFn: (data: UnitFormData) => apiService.createUnit(data),
    onSuccess: (newUnit) => {
      queryClient.invalidateQueries({ queryKey: ['units'] })
      toast.success(t('units.messages.createSuccess'))
      onUnitCreated?.(newUnit)
      handleReset()
      onClose()
    },
    onError: (error: any) => {
      console.error('Error creating unit:', error)
      toast.error(error.response?.data?.message || t('units.errors.createFailed'))
    },
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    createMutation.mutate(formData)
  }

  const handleReset = () => {
    setFormData({
      name: '',
      category: '',
      type: '',
    })
  }

  const handleInputChange = (field: keyof UnitFormData, value: string) => {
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
            {t('units.newUnit')}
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
                {t('units.fields.name')} *
              </label>
              <Input
                type="text"
                value={formData.name}
                onChange={(e) => handleInputChange('name', e.target.value)}
                required
                placeholder={t('units.placeholders.name')}
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                {t('units.fields.category')} *
              </label>
              <Input
                type="text"
                value={formData.category}
                onChange={(e) => handleInputChange('category', e.target.value)}
                required
                placeholder={t('units.placeholders.category')}
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                {t('units.fields.type')} *
              </label>
              <Input
                type="text"
                value={formData.type}
                onChange={(e) => handleInputChange('type', e.target.value)}
                required
                placeholder={t('units.placeholders.type')}
              />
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
              disabled={createMutation.isPending || !formData.name.trim() || !formData.category.trim() || !formData.type.trim()}
              className="flex items-center space-x-2"
            >
              {createMutation.isPending ? (
                <LoadingSpinner size="sm" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              <span>{t('units.createUnit')}</span>
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default UnitModal