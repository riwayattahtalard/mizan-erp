/**
 * Tests UI de la liste des articles : lecture (rendu depuis l'API) et
 * suppression (confirmation + appel API).
 */
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('react-hot-toast', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))

import { renderWithProviders } from '../../../../test/utils'
import { apiService } from '../../../../services/api'
import ArticlesList from '../ArticlesList'

const ARTICLES = {
  count: 1,
  results: [
    {
      id: 5, name: 'Détergent sol', article_type: 'consumable',
      article_type_display: 'Consommable', category_name: 'Consommables',
      sale_price: '12.50', cost: '7.00', profit_margin: 44.0,
      can_be_sold: true, can_be_purchased: true,
    },
  ],
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(apiService, 'getArticles').mockResolvedValue(ARTICLES)
  vi.spyOn(apiService, 'getArticleStats').mockResolvedValue({
    total_articles: 1, can_be_sold: 1, can_be_purchased: 1, with_barcode: 0,
    by_type: { consumable: 1 },
  })
  vi.spyOn(apiService, 'deleteArticle').mockResolvedValue(undefined)
})

describe('ArticlesList', () => {
  it('affiche les articles retournés par l\'API', async () => {
    renderWithProviders(<ArticlesList />, { route: '/articles' })

    expect(await screen.findByText('Détergent sol')).toBeInTheDocument()
    expect(screen.getByText('Consommables')).toBeInTheDocument()
    expect(apiService.getArticles).toHaveBeenCalled()
  })

  it('supprime un article après confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderWithProviders(<ArticlesList />, { route: '/articles' })

    const row = (await screen.findByText('Détergent sol')).closest('tr')!
    // Boutons de la ligne : voir, éditer, dupliquer, supprimer (le dernier).
    const buttons = within(row).getAllByRole('button')
    await userEvent.click(buttons[buttons.length - 1])

    await waitFor(() => expect(apiService.deleteArticle).toHaveBeenCalledWith(5))
  })

  it('ne supprime pas si la confirmation est refusée', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderWithProviders(<ArticlesList />, { route: '/articles' })

    const row = (await screen.findByText('Détergent sol')).closest('tr')!
    const buttons = within(row).getAllByRole('button')
    await userEvent.click(buttons[buttons.length - 1])

    expect(apiService.deleteArticle).not.toHaveBeenCalled()
  })
})
