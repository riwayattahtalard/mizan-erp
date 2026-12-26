import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import LanguageDetector from 'i18next-browser-languagedetector'
import Backend from 'i18next-http-backend'

import enTranslations from './locales/en.json'
import frTranslations from './locales/fr.json'

i18n
  .use(Backend)
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    // Français par défaut ; la préférence du compte (User.language) est
    // appliquée à la connexion et sauvegardée à chaque changement.
    fallbackLng: 'fr',
    debug: import.meta.env.DEV,

    interpolation: {
      escapeValue: false,
    },

    resources: {
      en: {
        translation: enTranslations,
      },
      fr: {
        translation: frTranslations,
      },
    },

    detection: {
      // Uniquement le choix explicite (localStorage), pas la langue du
      // navigateur : l'app démarre en français par défaut.
      order: ['localStorage'],
      caches: ['localStorage'],
    },
  })

// Correspondance entre la langue de l'UI ('fr'/'en') et le champ
// User.language du backend ('fr_FR'/'en_US').
export const apiLangToUi = (apiLang?: string): 'fr' | 'en' =>
  (apiLang || '').startsWith('en') ? 'en' : 'fr'

export const uiLangToApi = (uiLang: string): string =>
  uiLang.startsWith('en') ? 'en_US' : 'fr_FR'

export default i18n
