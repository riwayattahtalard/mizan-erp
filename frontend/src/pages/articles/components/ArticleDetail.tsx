import React from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { 
  ArrowLeft, 
  Edit, 
  Package, 
  Package2, 
} from 'lucide-react'

import { apiService } from '../../../services/api'
import { formatDT } from '../../../utils/currency'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDate } from '../../../utils/date'

const ArticleDetail: React.FC = () => {
  const { t } = useTranslation()
  const { id } = useParams()
  const navigate = useNavigate()

  const { data: article, isLoading, error } = useQuery({
    queryKey: ['article', id],
    queryFn: () => apiService.getArticle(Number(id)),
    enabled: Boolean(id),
  })

  const formatPrice = (price: string) => formatDT(price)

  const getTypeColor = (type: string) => {
    switch (type) {
      case 'stockable_product':
        return 'bg-brand-100 text-brand-800'
      case 'service':
        return 'bg-green-100 text-green-800'
      case 'consumable':
        return 'bg-yellow-100 text-yellow-800'
      default:
        return 'bg-gray-100 text-gray-800'
    }
  }

  if (isLoading) {
    return (
      <div className="p-6">
        <LoadingSpinner />
      </div>
    )
  }

  if (error || !article) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 rounded-md p-4">
          <p className="text-red-800">{t('articles.errors.notFound')}</p>
        </div>
      </div>
    )
  }

  return (
    <div className="p-6">
      {/* Header */}
      <div className="mb-6">
        <div className="flex items-center justify-between">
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
            <div className="flex items-center space-x-3">
              <div className="h-12 w-12 rounded-lg bg-brand-100 flex items-center justify-center">
                {article.article_type === 'service' ? (
                  <Package2 className="h-6 w-6 text-brand-600" />
                ) : (
                  <Package className="h-6 w-6 text-brand-600" />
                )}
              </div>
              <div>
                <h1 className="text-2xl font-semibold text-gray-900">
                  {article.name}
                </h1>
                <p className="text-sm text-gray-500">
                  {article.article_type_display}
                </p>
              </div>
            </div>
          </div>
          <div className="flex items-center space-x-3">
            <Link to={`/articles/${article.id}/edit`}>
              <Button variant="outline" size="sm" className="flex items-center space-x-2">
                <Edit className="h-4 w-4" />
                <span>{t('common.edit')}</span>
              </Button>
            </Link>
          </div>
        </div>
      </div>

      {/* Content */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Main Information */}
        <div className="lg:col-span-2 space-y-6">
          {/* Basic Info */}
          <div className="bg-white border border-gray-200 rounded-lg p-6">
            <h2 className="text-lg font-semibold text-gray-900 mb-4">
              {t('articles.detail.generalInfo')}
            </h2>
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.detail.name')}</label>
                <p className="text-gray-900">{article.name}</p>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.type')}</label>
                <div className="mt-1">
                  <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${getTypeColor(article.article_type)}`}>
                    {article.article_type_display}
                  </span>
                </div>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.category')}</label>
                <p className="text-gray-900">{article.category_name || t('articles.placeholders.selectCategory')}</p>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.barcode')}</label>
                <p className="text-gray-900">{article.barcode || t('articles.detail.notDefined')}</p>
              </div>
            </div>
          </div>

          {/* Pricing */}
          <div className="bg-white border border-gray-200 rounded-lg p-6">
            <h2 className="text-lg font-semibold text-gray-900 mb-4">
              {t('articles.pricingInformation')}
            </h2>
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.salePrice')}</label>
                <p className="text-lg font-semibold text-gray-900">{formatPrice(article.sale_price)}</p>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.cost')}</label>
                <p className="text-lg font-semibold text-gray-900">{formatPrice(article.cost)}</p>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.margin')}</label>
                <p className={`text-lg font-semibold ${
                  article.profit_margin > 0 
                    ? 'text-green-600' 
                    : article.profit_margin < 0 
                    ? 'text-red-600' 
                    : 'text-gray-900'
                }`}>
                  {article.profit_margin.toFixed(1)}%
                </p>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.profitAmount')}</label>
                <p className={`text-lg font-semibold ${
                  parseFloat(article.sale_price) - parseFloat(article.cost) > 0 
                    ? 'text-green-600' 
                    : parseFloat(article.sale_price) - parseFloat(article.cost) < 0 
                    ? 'text-red-600' 
                    : 'text-gray-900'
                }`}>
                  {formatPrice(String(parseFloat(article.sale_price) - parseFloat(article.cost)))}
                </p>
              </div>
            </div>
          </div>

          {/* Units */}
          <div className="bg-white border border-gray-200 rounded-lg p-6">
            <h2 className="text-lg font-semibold text-gray-900 mb-4">
              {t('articles.unitsInformation')}
            </h2>
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.unitOfMeasure')}</label>
                <p className="text-gray-900">{article.unit_of_measure_name || t('articles.detail.notDefined')}</p>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-500">{t('articles.fields.purchaseUnitOfMeasure')}</label>
                <p className="text-gray-900">{article.purchase_unit_of_measure_name || t('articles.detail.notDefined')}</p>
              </div>
            </div>
          </div>
        </div>

        {/* Sidebar */}
        <div className="space-y-6">
          {/* Status */}
          <div className="bg-white border border-gray-200 rounded-lg p-6">
            <h3 className="text-lg font-semibold text-gray-900 mb-4">
              {t('articles.fields.status')}
            </h3>
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm text-gray-500">{t('articles.status.sellable')}</span>
                <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${
                  article.can_be_sold 
                    ? 'bg-green-100 text-green-800' 
                    : 'bg-gray-100 text-gray-800'
                }`}>
                  {article.can_be_sold ? t('common.yes') : t('common.no')}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-sm text-gray-500">{t('articles.status.purchasable')}</span>
                <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${
                  article.can_be_purchased 
                    ? 'bg-brand-100 text-brand-800' 
                    : 'bg-gray-100 text-gray-800'
                }`}>
                  {article.can_be_purchased ? t('common.yes') : t('common.no')}
                </span>
              </div>
            </div>
          </div>

          {/* Meta */}
          <div className="bg-white border border-gray-200 rounded-lg p-6">
            <h3 className="text-lg font-semibold text-gray-900 mb-4">
              {t('articles.detail.info')}
            </h3>
            <div className="space-y-3 text-sm">
              <div>
                <span className="text-gray-500">{t('articles.detail.createdAt')}</span>
                <p className="text-gray-900">
                  {formatDate(article.created_at)}
                </p>
              </div>
              <div>
                <span className="text-gray-500">{t('articles.detail.updatedAt')}</span>
                <p className="text-gray-900">
                  {formatDate(article.updated_at)}
                </p>
              </div>
              <div>
                <span className="text-gray-500">ID:</span>
                <p className="text-gray-900">#{article.id}</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

export default ArticleDetail