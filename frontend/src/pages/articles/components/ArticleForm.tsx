import React, { useState, useEffect } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Save, ArrowLeft } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { ArticleFormData, Category, Unit } from '../../../types/article'
import { apiService } from '../../../services/api'
import { formatDT } from '../../../utils/currency'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import CategoryModal from './CategoryModal'
import UnitModal from './UnitModal'
import CustomFieldInputs from '../../../components/customfields/CustomFieldInputs'

const ArticleForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams()
  const queryClient = useQueryClient()
  const isEditing = Boolean(id)

  const [showCategoryModal, setShowCategoryModal] = useState(false)
  const [showUnitModal, setShowUnitModal] = useState(false)
  const [formData, setFormData] = useState<ArticleFormData>({
    name: '',
    // Champs ajoutés par la société (apps.customfields).
    custom_data: {},

    article_type: 'stockable_product',
    category: undefined,
    can_be_sold: true,
    can_be_purchased: true,
    sale_price: '0.00',
    cost: '0.00',
    barcode: '',
    unit_of_measure: undefined,
    purchase_unit_of_measure: undefined,
  })

  // Fetch existing article for editing
  const { data: existingArticle, isLoading: isLoadingArticle } = useQuery({
    queryKey: ['article', id],
    queryFn: () => apiService.getArticle(Number(id)),
    enabled: isEditing,
  })

  // Fetch categories
  const { data: categoriesData } = useQuery({
    queryKey: ['categories'],
    queryFn: () => apiService.getCategories(),
  })

  // Fetch units
  const { data: unitsData } = useQuery({
    queryKey: ['units'],
    queryFn: () => apiService.getUnits(),
  })

  const categories = categoriesData?.results || []
  const units = unitsData?.results || []

  // Load existing article data
  useEffect(() => {
    if (existingArticle && isEditing) {
      setFormData({
        name: existingArticle.name,
        custom_data: (existingArticle as any).custom_data || {},

        article_type: existingArticle.article_type,
        category: existingArticle.category,
        can_be_sold: existingArticle.can_be_sold,
        can_be_purchased: existingArticle.can_be_purchased,
        sale_price: existingArticle.sale_price,
        cost: existingArticle.cost,
        barcode: existingArticle.barcode,
        unit_of_measure: existingArticle.unit_of_measure,
        purchase_unit_of_measure: existingArticle.purchase_unit_of_measure,
      })
    }
  }, [existingArticle, isEditing])

  // Create/Update mutations
  const createMutation = useMutation({
    mutationFn: (data: ArticleFormData) => apiService.createArticle(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['articles'] })
      toast.success(t('articles.messages.createSuccess'))
      navigate('/articles')
    },
    onError: (error: any) => {
      console.error('Error creating article:', error)
      toast.error(error.response?.data?.message || t('articles.errors.createFailed'))
    },
  })

  const updateMutation = useMutation({
    mutationFn: (data: ArticleFormData) => apiService.updateArticle(Number(id), data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['articles'] })
      queryClient.invalidateQueries({ queryKey: ['article', id] })
      toast.success(t('articles.messages.updateSuccess'))
      navigate('/articles')
    },
    onError: (error: any) => {
      console.error('Error updating article:', error)
      toast.error(error.response?.data?.message || t('articles.errors.updateFailed'))
    },
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    
    if (isEditing) {
      updateMutation.mutate(formData)
    } else {
      createMutation.mutate(formData)
    }
  }

  const handleInputChange = (field: keyof ArticleFormData, value: any) => {
    setFormData(prev => ({
      ...prev,
      [field]: value
    }))
  }

  const handleCategoryCreated = (newCategory: Category) => {
    // Refresh categories and select the new one
    queryClient.invalidateQueries({ queryKey: ['categories'] })
    setFormData(prev => ({
      ...prev,
      category: newCategory.id
    }))
  }

  const handleUnitCreated = (newUnit: Unit) => {
    // Refresh units and select the new one
    queryClient.invalidateQueries({ queryKey: ['units'] })
    setFormData(prev => ({
      ...prev,
      unit_of_measure: newUnit.id
    }))
  }

  const isPending = createMutation.isPending || updateMutation.isPending

  if (isEditing && isLoadingArticle) {
    return (
      <div className="p-6">
        <LoadingSpinner />
      </div>
    )
  }

  return (
    <div className="p-6">
      {/* Header */}
      <div className="mb-6">
        <div className="flex items-center space-x-4">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => navigate('/articles')}
            className="flex items-center space-x-2"
          >
            <ArrowLeft className="h-4 w-4" />
            <span>{t('common.back')}</span>
          </Button>
          <div>
            <h1 className="text-2xl font-semibold text-gray-900">
              {isEditing ? t('articles.editArticle') : t('articles.createArticle')}
            </h1>
            <p className="text-sm text-gray-500 mt-1">
              {isEditing ? t('articles.editDescription') : t('articles.createDescription')}
            </p>
          </div>
        </div>
      </div>

      {/* Form */}
      <div className="bg-white border border-gray-200 rounded-lg">
        <form onSubmit={handleSubmit} className="p-6">
          <div className="space-y-8">
            {/* Basic Information */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('articles.basicInformation')}
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.name')} *
                  </label>
                  <Input
                    type="text"
                    value={formData.name}
                    onChange={(e) => handleInputChange('name', e.target.value)}
                    required
                    placeholder={t('articles.placeholders.name')}
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.articleType')} *
                  </label>
                  <select
                    value={formData.article_type}
                    onChange={(e) => handleInputChange('article_type', e.target.value)}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    required
                  >
                    <option value="stockable_product">{t('articles.types.stockable_product')}</option>
                    <option value="service">{t('articles.types.service')}</option>
                    <option value="consumable">{t('articles.types.consumable')}</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.category')}
                  </label>
                  <div className="flex items-center space-x-2">
                    <select
                      value={formData.category || ''}
                      onChange={(e) => handleInputChange('category', e.target.value ? parseInt(e.target.value) : undefined)}
                      className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    >
                      <option value="">{t('articles.placeholders.selectCategory')}</option>
                      {categories.map((category: Category) => (
                        <option key={category.id} value={category.id}>
                          {category.full_path}
                        </option>
                      ))}
                    </select>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setShowCategoryModal(true)}
                      className="flex items-center space-x-1"
                    >
                      <Plus className="h-4 w-4" />
                      <span>{t('articles.actions.newCategory')}</span>
                    </Button>
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.barcode')}
                  </label>
                  <Input
                    type="text"
                    value={formData.barcode}
                    onChange={(e) => handleInputChange('barcode', e.target.value)}
                    placeholder="Ex: 1234567890123"
                  />
                </div>
              </div>
            </div>

            {/* Sales & Purchase Options */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('articles.salesPurchaseOptions')}
              </h3>
              <div className="space-y-4">
                <div className="flex items-center space-x-6">
                  <label className="flex items-center space-x-3">
                    <input
                      type="checkbox"
                      checked={formData.can_be_sold}
                      onChange={(e) => handleInputChange('can_be_sold', e.target.checked)}
                      className="rounded border-gray-300 text-brand-600 focus:ring-brand-500"
                    />
                    <span className="text-sm font-medium text-gray-700">
                      {t('articles.fields.canBeSold')}
                    </span>
                  </label>
                  <label className="flex items-center space-x-3">
                    <input
                      type="checkbox"
                      checked={formData.can_be_purchased}
                      onChange={(e) => handleInputChange('can_be_purchased', e.target.checked)}
                      className="rounded border-gray-300 text-brand-600 focus:ring-brand-500"
                    />
                    <span className="text-sm font-medium text-gray-700">
                      {t('articles.fields.canBePurchased')}
                    </span>
                  </label>
                </div>
              </div>
            </div>

            {/* Pricing */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('articles.pricingInformation')}
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.salePrice')} (DT)
                  </label>
                  <Input
                    type="number"
                    step="0.001"
                    min="0"
                    value={formData.sale_price}
                    onChange={(e) => handleInputChange('sale_price', e.target.value)}
                    placeholder="0.00"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.cost')} (DT)
                  </label>
                  <Input
                    type="number"
                    step="0.001"
                    min="0"
                    value={formData.cost}
                    onChange={(e) => handleInputChange('cost', e.target.value)}
                    placeholder="0.00"
                  />
                </div>
              </div>
              {/* Profit Calculation */}
              {formData.sale_price && formData.cost && parseFloat(formData.cost) > 0 && (
                <div className="mt-4 p-4 bg-gray-50 rounded-lg">
                  <div className="text-sm text-gray-600">
                    <div className="flex justify-between">
                      <span>{t('articles.fields.profitAmount')}:</span>
                      <span className="font-medium">
                        {formatDT(parseFloat(formData.sale_price) - parseFloat(formData.cost))}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>{t('articles.fields.profitMargin')} (%):</span>
                      <span className="font-medium">
                        {(((parseFloat(formData.sale_price) - parseFloat(formData.cost)) / parseFloat(formData.cost)) * 100).toFixed(1)}%
                      </span>
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Units */}
            <div>
              <h3 className="text-lg font-medium text-gray-900 mb-4">
                {t('articles.unitsInformation')}
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.unitOfMeasure')}
                  </label>
                  <div className="flex items-center space-x-2">
                    <select
                      value={formData.unit_of_measure || ''}
                      onChange={(e) => handleInputChange('unit_of_measure', e.target.value ? parseInt(e.target.value) : undefined)}
                      className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                    >
                      <option value="">{t('articles.placeholders.selectUnit')}</option>
                      {units.map((unit: Unit) => (
                        <option key={unit.id} value={unit.id}>
                          {unit.name} ({unit.category})
                        </option>
                      ))}
                    </select>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setShowUnitModal(true)}
                      className="flex items-center space-x-1"
                    >
                      <Plus className="h-4 w-4" />
                      <span>{t('units.newUnit')}</span>
                    </Button>
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    {t('articles.fields.purchaseUnitOfMeasure')}
                  </label>
                  <select
                    value={formData.purchase_unit_of_measure || ''}
                    onChange={(e) => handleInputChange('purchase_unit_of_measure', e.target.value ? parseInt(e.target.value) : undefined)}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500"
                  >
                    <option value="">{t('articles.placeholders.selectUnit')}</option>
                    {units.map((unit: Unit) => (
                      <option key={unit.id} value={unit.id}>
                        {unit.name} ({unit.category})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>
          </div>

          {/* Actions */}
        <CustomFieldInputs
          card
          target="articles.article"
          value={(formData as any).custom_data || {}}
          onChange={(valeurs) => handleInputChange('custom_data' as any, valeurs)}
          disabled={isPending}
          title="Informations complémentaires"
        />

          <div className="flex items-center justify-end space-x-3 mt-8 pt-6 border-t border-gray-200">
            <Button
              type="button"
              variant="outline"
              onClick={() => navigate('/articles')}
              disabled={isPending}
            >
              {t('common.cancel')}
            </Button>
            <Button
              type="submit"
              disabled={isPending || !formData.name.trim()}
              className="flex items-center space-x-2"
            >
              {isPending ? (
                <LoadingSpinner size="sm" />
              ) : (
                <Save className="h-4 w-4" />
              )}
              <span>{isEditing ? t('common.update') : t('articles.actions.create')}</span>
            </Button>
          </div>
        </form>
      </div>

      {/* Category Modal */}
      <CategoryModal
        isOpen={showCategoryModal}
        onClose={() => setShowCategoryModal(false)}
        onCategoryCreated={handleCategoryCreated}
      />

      {/* Unit Modal */}
      <UnitModal
        isOpen={showUnitModal}
        onClose={() => setShowUnitModal(false)}
        onUnitCreated={handleUnitCreated}
      />
    </div>
  )
}

export default ArticleForm