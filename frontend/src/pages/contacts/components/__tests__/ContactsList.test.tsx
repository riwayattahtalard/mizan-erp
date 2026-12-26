/**
 * Tests UI de la liste des contacts : lecture (rendu des lignes depuis
 * l'API) et suppression (confirmation + appel API).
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
import ContactsList from '../ContactsList'

const CONTACTS = {
  count: 2,
  results: [
    {
      id: 1, name: 'Client Alpha', display_name: 'Client Alpha', is_company: false,
      email: 'alpha@example.com', phone: '71000000', status: 'customer',
    },
    {
      id: 2, name: 'Société Beta', display_name: 'Société Beta', is_company: true,
      contact_person_name: 'Mme Ben Ali', email: 'beta@example.com', phone: '71111111',
      status: 'occasional',
    },
  ],
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(apiService, 'getContacts').mockResolvedValue(CONTACTS)
  vi.spyOn(apiService, 'deleteContact').mockResolvedValue(undefined)
})

describe('ContactsList', () => {
  it('affiche les contacts retournés par l\'API', async () => {
    renderWithProviders(<ContactsList />, { route: '/contacts' })

    expect(await screen.findByText('Client Alpha')).toBeInTheDocument()
    expect(screen.getByText('Société Beta')).toBeInTheDocument()
    expect(screen.getByText('alpha@example.com')).toBeInTheDocument()
    // /contacts montre TOUT le portefeuille. Le filtre is_company: false
    // d'avant n'affichait que les personnes physiques sans le dire, et les
    // entreprises n'étaient atteignables que par une entrée de menu dont le
    // libellé était synonyme de « Mes sociétés ». Elles se filtrent désormais
    // par l'onglet « Entreprises » (/entreprises).
    expect(apiService.getContacts).toHaveBeenCalledWith(
      expect.objectContaining({ is_company: undefined, page: 1 }),
    )
  })

  it('restreint aux entreprises sur /entreprises', async () => {
    renderWithProviders(<ContactsList />, { route: '/entreprises' })

    await screen.findByText('Société Beta')
    expect(apiService.getContacts).toHaveBeenCalledWith(
      expect.objectContaining({ is_company: true }),
    )
  })

  it('supprime un contact après confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderWithProviders(<ContactsList />, { route: '/contacts' })

    const row = (await screen.findByText('Client Alpha')).closest('tr')!
    await userEvent.click(within(row).getByTitle('common.delete'))

    await waitFor(() => expect(apiService.deleteContact).toHaveBeenCalledWith(1))
  })

  it('ne supprime pas si la confirmation est refusée', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderWithProviders(<ContactsList />, { route: '/contacts' })

    const row = (await screen.findByText('Client Alpha')).closest('tr')!
    await userEvent.click(within(row).getByTitle('common.delete'))

    expect(apiService.deleteContact).not.toHaveBeenCalled()
  })
})
