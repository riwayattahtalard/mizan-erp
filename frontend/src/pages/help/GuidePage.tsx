import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { BookOpen, ArrowRight, Route as RouteIcon, ExternalLink } from 'lucide-react'

import { GUIDE_SECTIONS, WORKFLOWS } from '../../content/guide'
import { canAccessHref } from '../../config/modules'
import { useEntitlements } from '../../hooks/useFeature'
import { useAppSelector } from '../../store'

// Guide de l'application : chaque section expliquée + les parcours complets
// (de la création du client jusqu'à la comptabilité) qui relient les sections.
const GuidePage: React.FC = () => {
  const { t } = useTranslation()
  const [active, setActive] = useState<string>('workflows')
  const user = useAppSelector((s) => s.auth.user)
  const { modeOf } = useEntitlements()

  // Le guide décrit l'application telle qu'on l'a : documenter une section
  // qu'on ne peut pas ouvrir — option non souscrite ou section interdite —
  // fait chercher dans le menu une entrée qui n'y sera jamais.
  const sections = GUIDE_SECTIONS.filter(
    (s) => canAccessHref(user as any, s.href) &&
           (!s.feature || modeOf(s.feature) !== 'hidden'),
  )

  const scrollTo = (id: string) => {
    setActive(id)
    document.getElementById(`guide-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <div className="p-6 max-w-6xl mx-auto">
      <div className="mb-6">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-900 dark:text-white">
          <BookOpen className="h-6 w-6 text-brand-600" />
          {t('help.guide.title')}
        </h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{t('help.guide.subtitle')}</p>
      </div>

      <div className="flex gap-8">
        {/* Sommaire */}
        <nav className="hidden lg:block w-56 shrink-0">
          <div className="sticky top-6 space-y-1 text-sm">
            <button onClick={() => scrollTo('workflows')}
              className={`block w-full text-left px-3 py-1.5 rounded font-medium ${active === 'workflows' ? 'bg-brand-50 text-brand-700' : 'text-gray-600 hover:bg-gray-50'}`}>
              {t('help.guide.workflows')}
            </button>
            <div className="pt-2 pb-1 px-3 text-xs font-semibold uppercase tracking-wide text-gray-400">
              {t('help.guide.sections')}
            </div>
            {sections.map((s) => (
              <button key={s.key} onClick={() => scrollTo(s.key)}
                className={`block w-full text-left px-3 py-1.5 rounded ${active === s.key ? 'bg-brand-50 text-brand-700' : 'text-gray-600 hover:bg-gray-50'}`}>
                {s.title}
              </button>
            ))}
          </div>
        </nav>

        {/* Contenu */}
        <div className="flex-1 min-w-0 space-y-10">
          {/* Parcours de bout en bout */}
          <section id="guide-workflows" className="scroll-mt-6">
            <h2 className="flex items-center gap-2 text-lg font-semibold text-gray-900 dark:text-white mb-1">
              <RouteIcon className="h-5 w-5 text-brand-600" />
              {t('help.guide.workflows')}
            </h2>
            <p className="text-sm text-gray-500 mb-4">{t('help.guide.workflowsHint')}</p>
            <div className="space-y-6">
              {WORKFLOWS.map((wf) => (
                <div key={wf.key} className="rounded-xl border border-gray-200 dark:border-gray-700 p-5">
                  <h3 className="font-semibold text-gray-900 dark:text-white">{wf.title}</h3>
                  <p className="text-sm text-gray-500 mb-4">{wf.description}</p>
                  <ol className="space-y-3">
                    {wf.steps.map((step, i) => (
                      <li key={i} className="flex gap-3 text-sm">
                        <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-600 text-xs font-bold text-white">
                          {i + 1}
                        </span>
                        <div>
                          <Link to={step.href} className="font-medium text-brand-600 hover:underline">
                            {step.section}
                          </Link>
                          <span className="text-gray-700 dark:text-gray-300"> — {step.text}</span>
                        </div>
                      </li>
                    ))}
                  </ol>
                </div>
              ))}
            </div>
          </section>

          {/* Fiches par section */}
          <section>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">{t('help.guide.sections')}</h2>
            <div className="space-y-6">
              {sections.map((s) => (
                <div key={s.key} id={`guide-${s.key}`} className="scroll-mt-6 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
                  <div className="flex items-center justify-between gap-3 mb-1">
                    <h3 className="font-semibold text-gray-900 dark:text-white">{s.title}</h3>
                    <Link to={s.href} className="inline-flex items-center gap-1 text-xs text-brand-600 hover:underline whitespace-nowrap">
                      {t('help.guide.open')} <ExternalLink className="h-3 w-3" />
                    </Link>
                  </div>
                  <p className="text-sm text-gray-600 dark:text-gray-300 mb-3">{s.purpose}</p>
                  <ul className="space-y-1.5">
                    {s.points.map((p, i) => (
                      <li key={i} className="flex gap-2 text-sm text-gray-700 dark:text-gray-300">
                        <ArrowRight className="h-4 w-4 mt-0.5 shrink-0 text-gray-300" />
                        <span><Emphasis text={p} /></span>
                      </li>
                    ))}
                  </ul>
                  {s.example && (
                    <p className="mt-3 rounded-lg bg-amber-50/70 dark:bg-amber-900/20 px-3 py-2 text-xs text-amber-900 dark:text-amber-300">
                      💡 <span className="font-semibold">{t('help.guide.example', 'Exemple')} :</span> {s.example}
                    </p>
                  )}
                  {s.connections && (
                    <p className="mt-3 rounded-lg bg-brand-50/60 dark:bg-brand-800/20 px-3 py-2 text-xs text-brand-800 dark:text-brand-300">
                      🔗 {s.connections}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}

/**
 * Met en gras les passages entourés de `**` dans le contenu du guide.
 *
 * Les fiches sont longues : une amorce en gras permet de balayer une liste de
 * quinze points sans tout lire. On se limite volontairement au gras — le guide
 * est du texte, pas une page de mise en forme.
 */
const Emphasis: React.FC<{ text: string }> = ({ text }) => (
  <>
    {text.split('**').map((chunk, i) => (
      i % 2 ? <strong key={i} className="font-semibold text-gray-900 dark:text-white">{chunk}</strong>
        : <React.Fragment key={i}>{chunk}</React.Fragment>
    ))}
  </>
)

export default GuidePage
