import React from 'react'
import { useTranslation } from 'react-i18next'
import { Globe } from 'lucide-react'

import { useAppDispatch, useAppSelector } from '../../store'
import { setLanguage } from '../../store/slices/uiSlice'
import { uiLangToApi } from '../../i18n'
import { apiService } from '../../services/api'

const LanguageSwitcher: React.FC = () => {
  const { i18n } = useTranslation()
  const dispatch = useAppDispatch()
  const { language } = useAppSelector((state) => state.ui)
  const { isAuthenticated } = useAppSelector((state) => state.auth)

  const languages = [
    { code: 'en', name: 'English', flag: '🇺🇸' },
    { code: 'fr', name: 'Français', flag: '🇫🇷' },
  ]

  const handleLanguageChange = (langCode: 'en' | 'fr') => {
    dispatch(setLanguage(langCode))
    i18n.changeLanguage(langCode)
    // Sauvegarde la préférence dans le compte : elle sera réappliquée à la
    // connexion, sur n'importe quel appareil.
    if (isAuthenticated) {
      apiService.updateUserProfile({ language: uiLangToApi(langCode) })
        .catch((err) => console.warn('Could not save language preference:', err))
    }
  }

  return (
    <div className="relative group">
      <button className="flex items-center space-x-2 px-3 py-2 rounded-md text-sm font-medium text-gray-700 hover:text-gray-900 hover:bg-gray-100 transition-colors">
        <Globe className="h-4 w-4" />
        <span className="hidden sm:block">
          {languages.find(lang => lang.code === language)?.flag}
        </span>
      </button>
      
      <div className="absolute right-0 mt-2 w-48 bg-white rounded-md shadow-lg ring-1 ring-black ring-opacity-5 opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all duration-200 z-50">
        <div className="py-1">
          {languages.map((lang) => (
            <button
              key={lang.code}
              onClick={() => handleLanguageChange(lang.code as 'en' | 'fr')}
              className={`flex items-center w-full px-4 py-2 text-sm text-left hover:bg-gray-100 transition-colors ${
                language === lang.code ? 'bg-brand-50 text-brand-700' : 'text-gray-700'
              }`}
            >
              <span className="mr-3">{lang.flag}</span>
              {lang.name}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

export default LanguageSwitcher
