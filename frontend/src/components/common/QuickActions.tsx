import React, { useState, useRef, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { 
  Plus, 
  Users, 
  MapPin, 
  Building2,
  UserPlus,
  Zap
} from 'lucide-react'

const QuickActions: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [isOpen, setIsOpen] = useState(false)
  const dropdownRef = useRef<HTMLDivElement>(null)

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

  const quickActions = [
    {
      title: t('contacts.createContact'),
      description: t('contacts.createContactDescription'),
      href: '/contacts/new',
      icon: Users,
      color: 'bg-brand-500',
      shortcut: 'C',
    },
    {
      title: t('sites.createSite'),
      description: t('sites.createSiteDescription'),
      href: '/sites/new',
      icon: MapPin,
      color: 'bg-green-500',
      shortcut: 'S',
    },
    {
      title: t('companies.createCompany'),
      description: t('companies.createCompanyDescription'),
      href: '/companies/new',
      icon: Building2,
      color: 'bg-indigo-500',
      shortcut: 'O',
    },
    {
      title: t('users.createUser'),
      description: t('users.createUserDescription'),
      href: '/users/new',
      icon: UserPlus,
      color: 'bg-pink-500',
      shortcut: 'U',
    },
  ]

  const handleActionClick = (href: string) => {
    navigate(href)
    setIsOpen(false)
  }

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center space-x-2 px-3 py-2 rounded-md text-sm font-medium text-white bg-brand-600 hover:bg-brand-700 transition-colors"
        title={t('dashboard.quickActions')}
      >
        <Zap className="h-4 w-4" />
        <span className="hidden sm:block">{t('dashboard.quickActions')}</span>
        <Plus className={`h-4 w-4 transition-transform ${isOpen ? 'rotate-45' : ''}`} />
      </button>

      {isOpen && (
        <div className="absolute right-0 mt-2 w-80 bg-white rounded-lg shadow-lg ring-1 ring-black ring-opacity-5 z-50">
          <div className="p-4">
            <div className="flex items-center space-x-2 mb-4">
              <Zap className="h-5 w-5 text-brand-600" />
              <h3 className="text-lg font-medium text-gray-900">
                {t('dashboard.quickActions')}
              </h3>
            </div>
            
            <div className="space-y-2">
              {quickActions.map((action, index) => (
                <button
                  key={index}
                  onClick={() => handleActionClick(action.href)}
                  className="w-full flex items-center p-3 rounded-lg border border-gray-200 hover:border-gray-300 hover:bg-gray-50 transition-colors text-left"
                >
                  <div className={`p-2 rounded-lg ${action.color} mr-3 flex-shrink-0`}>
                    <action.icon className="h-4 w-4 text-white" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <h4 className="text-sm font-medium text-gray-900 truncate">
                      {action.title}
                    </h4>
                    <p className="text-xs text-gray-500 truncate">
                      {action.description}
                    </p>
                  </div>
                  <div className="flex-shrink-0 ml-2">
                    <kbd className="inline-flex items-center px-2 py-1 text-xs font-medium text-gray-500 bg-gray-100 border border-gray-200 rounded">
                      ⌘{action.shortcut}
                    </kbd>
                  </div>
                </button>
              ))}
            </div>
            
            <div className="mt-4 pt-4 border-t border-gray-200">
              <p className="text-xs text-gray-500 text-center">
                {t('dashboard.quickActionsHint')}
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default QuickActions
