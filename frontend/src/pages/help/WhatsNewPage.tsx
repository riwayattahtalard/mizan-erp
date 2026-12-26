import React from 'react'
import { useTranslation } from 'react-i18next'
import { Sparkles } from 'lucide-react'

import { CHANGELOG } from '../../content/changelog'
import { formatDateLong } from '../../utils/date'

// Journal des nouveautés : une entrée par déploiement (voir content/changelog.ts).
const WhatsNewPage: React.FC = () => {
  const { t } = useTranslation()

  return (
    <div className="p-6 max-w-3xl mx-auto space-y-8">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-900 dark:text-white">
          <Sparkles className="h-6 w-6 text-amber-500" />
          {t('help.whatsNew.title')}
        </h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{t('help.whatsNew.subtitle')}</p>
      </div>

      <div className="relative border-l-2 border-brand-100 dark:border-brand-800 pl-6 space-y-10">
        {CHANGELOG.map((release, i) => (
          <div key={release.date + i} className="relative">
            <span className={`absolute -left-[31px] top-1 h-4 w-4 rounded-full border-2 border-white ${i === 0 ? 'bg-brand-600' : 'bg-brand-200 dark:bg-brand-800'}`} />
            <div className="flex flex-wrap items-baseline gap-2">
              <h2 className="text-lg font-semibold text-gray-900 dark:text-white">{release.title}</h2>
              {i === 0 && (
                <span className="rounded-full bg-brand-100 px-2 py-0.5 text-xs font-medium text-brand-700">
                  {t('help.whatsNew.latest')}
                </span>
              )}
            </div>
            <p className="text-xs text-gray-400 mb-3">{formatDateLong(release.date)}</p>
            <ul className="space-y-2">
              {release.items.map((item, j) => (
                <li key={j} className="flex gap-2 text-sm">
                  <span className="mt-0.5 shrink-0 rounded bg-gray-100 dark:bg-gray-800 px-1.5 py-0.5 text-xs font-medium text-gray-600 dark:text-gray-300">
                    {item.section}
                  </span>
                  <span className="text-gray-700 dark:text-gray-300">{item.text}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  )
}

export default WhatsNewPage
