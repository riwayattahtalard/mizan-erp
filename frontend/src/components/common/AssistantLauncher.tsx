import React from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Bot } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import AssistantPanel from './AssistantPanel'

/**
 * Bouton flottant ouvrant l'assistant, monté dans le layout pour être
 * joignable depuis n'importe quelle page.
 *
 * Il ne s'affiche que si le moteur est réellement configuré et joignable : un
 * bouton qui ouvre un panneau en erreur est pire que pas de bouton. Le statut
 * est demandé une fois par session (`staleTime` long) — l'assistant est
 * facultatif, il ne doit rien coûter aux sociétés qui n'y ont pas souscrit.
 */
const AssistantLauncher: React.FC = () => {
  const { t } = useTranslation()
  const [open, setOpen] = React.useState(false)
  const { isAuthenticated } = useAppSelector((state) => state.auth)
  const { currentCompany } = useAppSelector((state) => state.company)

  const { data: statut } = useQuery({
    queryKey: ['ai-status', currentCompany?.id],
    queryFn: () => apiService.getAiStatus(),
    enabled: isAuthenticated && !!currentCompany,
    retry: false,
    staleTime: 30 * 60 * 1000,
  })

  if (!statut?.enabled) return null

  return (
    <>
      {!open && (
        <button
          onClick={() => setOpen(true)}
          title={t('assistant.title', 'Assistant')}
          aria-label={t('assistant.title', 'Assistant')}
          className="fixed bottom-6 right-6 z-30 flex h-12 w-12 items-center justify-center rounded-full bg-brand-600 text-white shadow-lg transition-transform hover:scale-105 hover:bg-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-400 focus:ring-offset-2"
        >
          <Bot className="h-5 w-5" />
        </button>
      )}
      <AssistantPanel open={open} onClose={() => setOpen(false)} />
    </>
  )
}

export default AssistantLauncher
