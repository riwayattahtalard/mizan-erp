/**
 * Tests UI du formulaire contact : création (saisie + envoi du bon payload
 * à l'API) et validation côté client (nom obligatoire).
 */
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { screen, waitFor, fireEvent } from '@testing-library/react'

// ContactForm tire `utils/date`, qui importe la configuration i18n : le mock
// doit donc exposer `initReactI18next`, sinon le module échoue au chargement.
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('react-hot-toast', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))

import { renderWithProviders } from '../../../../test/utils'
import { apiService } from '../../../../services/api'
import ContactForm from '../ContactForm'

// L'input du nom n'a pas de htmlFor : on le retrouve via le texte du label.
const nameInput = () =>
  screen.getByText('contacts.fields.name').closest('div')!.querySelector('input')!

const renderCreateForm = () =>
  renderWithProviders(<ContactForm />, { route: '/contacts/new', path: '/contacts/new' })

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(apiService, 'getContacts').mockResolvedValue({ count: 0, results: [] })
  vi.spyOn(apiService, 'getArticles').mockResolvedValue({ count: 0, results: [] })
  vi.spyOn(apiService, 'getContactDocuments').mockResolvedValue([])
  vi.spyOn(apiService, 'createContact').mockResolvedValue({ id: 1 })
})

describe('ContactForm (création)', () => {
  it('envoie le contact saisi à l\'API', async () => {
    const { container } = renderCreateForm()

    fireEvent.change(nameInput(), { target: { value: 'Nouveau Client' } })
    fireEvent.submit(container.querySelector('form')!)

    await waitFor(() => expect(apiService.createContact).toHaveBeenCalledTimes(1))
    const payload = (apiService.createContact as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(payload.name).toBe('Nouveau Client')
    expect(payload.is_company).toBe(false)
  })

  it('bloque l\'envoi si le nom est vide', async () => {
    const { container } = renderCreateForm()

    fireEvent.submit(container.querySelector('form')!)

    expect(await screen.findByText('contacts.validation.nameRequired')).toBeInTheDocument()
    expect(apiService.createContact).not.toHaveBeenCalled()
  })

  it('bloque l\'envoi si l\'email est invalide', async () => {
    const { container } = renderCreateForm()

    fireEvent.change(nameInput(), { target: { value: 'Client Email' } })
    const emailLabel = screen.getByText('contacts.fields.email')
    const emailInput = emailLabel.closest('div')!.querySelector('input')!
    fireEvent.change(emailInput, { target: { value: 'pas-un-email' } })
    fireEvent.submit(container.querySelector('form')!)

    expect(await screen.findByText('contacts.validation.emailInvalid')).toBeInTheDocument()
    expect(apiService.createContact).not.toHaveBeenCalled()
  })
})
