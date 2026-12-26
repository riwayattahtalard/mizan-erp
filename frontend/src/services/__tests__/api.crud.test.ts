/**
 * Tests CRUD de la couche API frontend (apiService).
 *
 * Axios est mocké : on vérifie que chaque méthode CRUD appelle le bon
 * endpoint avec la bonne méthode HTTP et le bon payload, et retourne
 * les données de la réponse — le contrat entre le front et l'API Django.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest'

vi.mock('axios', () => {
  const instance = {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    interceptors: {
      request: { use: vi.fn() },
      response: { use: vi.fn() },
    },
  }
  return { default: { create: vi.fn(() => instance) } }
})
vi.mock('../../store', () => ({
  store: {
    getState: () => ({ auth: { token: null, refreshToken: null }, company: { currentCompany: null } }),
    dispatch: vi.fn(),
  },
}))
vi.mock('../../store/slices/authSlice', () => ({
  logout: vi.fn(),
  setTokens: vi.fn(),
}))

import axios from 'axios'
import { apiService } from '../api'

// apiService détient l'unique instance renvoyée par le mock d'axios.create.
const http = (axios.create as ReturnType<typeof vi.fn>)() as unknown as {
  get: ReturnType<typeof vi.fn>
  post: ReturnType<typeof vi.fn>
  patch: ReturnType<typeof vi.fn>
  put: ReturnType<typeof vi.fn>
  delete: ReturnType<typeof vi.fn>
}

beforeEach(() => {
  http.get.mockReset().mockResolvedValue({ data: { id: 1 } })
  http.post.mockReset().mockResolvedValue({ data: { id: 1 } })
  http.patch.mockReset().mockResolvedValue({ data: { id: 1 } })
  http.put.mockReset().mockResolvedValue({ data: { id: 1 } })
  http.delete.mockReset().mockResolvedValue({ data: undefined })
})

describe('Contacts CRUD', () => {
  it('crée un contact via POST /contacts/', async () => {
    const payload = { name: 'Client Alpha', email: 'alpha@example.com' }
    const data = await apiService.createContact(payload)
    expect(http.post).toHaveBeenCalledWith('/contacts/', payload)
    expect(data).toEqual({ id: 1 })
  })

  it('liste les contacts via GET /contacts/', async () => {
    await apiService.getContacts({ search: 'alpha' })
    expect(http.get).toHaveBeenCalledWith('/contacts/', { params: { search: 'alpha' } })
  })

  it('lit un contact via GET /contacts/:id/', async () => {
    await apiService.getContact(7)
    expect(http.get).toHaveBeenCalledWith('/contacts/7/')
  })

  it('met à jour un contact via PATCH /contacts/:id/', async () => {
    await apiService.updateContact(7, { name: 'Modifié' })
    expect(http.patch).toHaveBeenCalledWith('/contacts/7/', { name: 'Modifié' })
  })

  it('supprime un contact via DELETE /contacts/:id/', async () => {
    await apiService.deleteContact(7)
    expect(http.delete).toHaveBeenCalledWith('/contacts/7/')
  })
})

describe('Sites CRUD', () => {
  it('crée, lit, met à jour et supprime un site', async () => {
    await apiService.createSite({ code: 'S001', designation: 'Agence' })
    expect(http.post).toHaveBeenCalledWith('/sites/', { code: 'S001', designation: 'Agence' })

    await apiService.getSite(3)
    expect(http.get).toHaveBeenCalledWith('/sites/3/')

    await apiService.updateSite(3, { designation: 'Agence Lac' })
    expect(http.patch).toHaveBeenCalledWith('/sites/3/', { designation: 'Agence Lac' })

    await apiService.deleteSite(3)
    expect(http.delete).toHaveBeenCalledWith('/sites/3/')
  })

  it('liste les catégories de sites via GET /sites/categories/', async () => {
    await apiService.getSiteCategories()
    expect(http.get).toHaveBeenCalledWith('/sites/categories/')
  })
})

describe('Contrats et produits CRUD', () => {
  it('gère le cycle CRUD des contrats', async () => {
    await apiService.createContract({ title: 'Contrat', contact: 1 })
    expect(http.post).toHaveBeenCalledWith('/contracts/', { title: 'Contrat', contact: 1 })

    await apiService.updateContract(5, { status: 'active' })
    expect(http.patch).toHaveBeenCalledWith('/contracts/5/', { status: 'active' })

    await apiService.deleteContract(5)
    expect(http.delete).toHaveBeenCalledWith('/contracts/5/')
  })

})

describe('Articles, catégories et unités CRUD', () => {
  it('gère le cycle CRUD des articles', async () => {
    await apiService.createArticle({ name: 'Détergent', article_type: 'consumable' })
    expect(http.post).toHaveBeenCalledWith('/articles/articles/', { name: 'Détergent', article_type: 'consumable' })

    await apiService.getArticle(9)
    expect(http.get).toHaveBeenCalledWith('/articles/articles/9/')

    await apiService.updateArticle(9, { sale_price: '15.00' })
    expect(http.patch).toHaveBeenCalledWith('/articles/articles/9/', { sale_price: '15.00' })

    await apiService.deleteArticle(9)
    expect(http.delete).toHaveBeenCalledWith('/articles/articles/9/')
  })

  it('gère le cycle CRUD des catégories', async () => {
    await apiService.createCategory({ name: 'Consommables' })
    expect(http.post).toHaveBeenCalledWith('/articles/categories/', { name: 'Consommables' })

    await apiService.updateCategory(4, { name: 'Renommée' })
    expect(http.patch).toHaveBeenCalledWith('/articles/categories/4/', { name: 'Renommée' })

    await apiService.deleteCategory(4)
    expect(http.delete).toHaveBeenCalledWith('/articles/categories/4/')
  })

  it('gère le cycle CRUD des unités', async () => {
    await apiService.createUnit({ name: 'Litre', category: 'Volume', type: 'reference' })
    expect(http.post).toHaveBeenCalledWith('/articles/units/', { name: 'Litre', category: 'Volume', type: 'reference' })

    await apiService.updateUnit(6, { name: 'Litre (L)' })
    expect(http.patch).toHaveBeenCalledWith('/articles/units/6/', { name: 'Litre (L)' })

    await apiService.deleteUnit(6)
    expect(http.delete).toHaveBeenCalledWith('/articles/units/6/')
  })
})

describe('Planning (rendez-vous) CRUD', () => {
  it('gère le cycle CRUD des rendez-vous', async () => {
    const payload = { agent: 1, client: 2, date: '2030-06-15', start_time: '09:00' }
    await apiService.createAppointment(payload)
    expect(http.post).toHaveBeenCalledWith('/scheduling/appointments/', payload)

    await apiService.updateAppointment(8, { notes: 'Reporté' })
    expect(http.patch).toHaveBeenCalledWith('/scheduling/appointments/8/', { notes: 'Reporté' })

    await apiService.deleteAppointment(8)
    expect(http.delete).toHaveBeenCalledWith('/scheduling/appointments/8/')
  })

  it('déballe la pagination des rendez-vous (results)', async () => {
    http.get.mockResolvedValue({ data: { results: [{ id: 1 }, { id: 2 }] } })
    const data = await apiService.getAppointments()
    expect(data).toEqual([{ id: 1 }, { id: 2 }])
  })
})

describe('Achats CRUD', () => {
  it('gère le cycle CRUD des factures d\'achat', async () => {
    const payload = { supplier: 3, invoice_number: 'FA-001', invoice_date: '2026-06-01' }
    await apiService.createPurchaseInvoice(payload)
    expect(http.post).toHaveBeenCalledWith('/purchasing/invoices/', payload)

    await apiService.updatePurchaseInvoice(11, { notes: 'Pointée' })
    expect(http.patch).toHaveBeenCalledWith('/purchasing/invoices/11/', { notes: 'Pointée' })

    await apiService.deletePurchaseInvoice(11)
    expect(http.delete).toHaveBeenCalledWith('/purchasing/invoices/11/')
  })

  it('gère le cycle CRUD des fournisseurs d\'articles', async () => {
    await apiService.createArticleSupplier({ article: 1, supplier: 2, cost: '5.500' })
    expect(http.post).toHaveBeenCalledWith('/purchasing/article-suppliers/', { article: 1, supplier: 2, cost: '5.500' })

    await apiService.updateArticleSupplier(4, { cost: '6.000' })
    expect(http.patch).toHaveBeenCalledWith('/purchasing/article-suppliers/4/', { cost: '6.000' })

    await apiService.deleteArticleSupplier(4)
    expect(http.delete).toHaveBeenCalledWith('/purchasing/article-suppliers/4/')
  })
})

describe('Utilisateurs et sociétés CRUD', () => {
  it('gère le cycle CRUD des utilisateurs', async () => {
    await apiService.createUser({ username: 'agent1' })
    expect(http.post).toHaveBeenCalledWith('/auth/users/', { username: 'agent1' })

    await apiService.updateUser(2, { first_name: 'Ali' })
    expect(http.patch).toHaveBeenCalledWith('/auth/users/2/', { first_name: 'Ali' })

    await apiService.deleteUser(2)
    expect(http.delete).toHaveBeenCalledWith('/auth/users/2/')
  })

  it('gère le cycle CRUD des sociétés', async () => {
    // Sans logo à téléverser, le payload part en JSON et la config axios est
    // laissée à undefined (pas de surcharge d'en-têtes multipart).
    await apiService.createCompany({ name: 'ACME' })
    expect(http.post).toHaveBeenCalledWith('/companies/', { name: 'ACME' }, undefined)

    await apiService.updateCompany(1, { name: 'ACME SARL' })
    expect(http.patch).toHaveBeenCalledWith('/companies/1/', { name: 'ACME SARL' }, undefined)

    await apiService.deleteCompany(1)
    expect(http.delete).toHaveBeenCalledWith('/companies/1/')
  })

  it('login envoie username/password à /auth/login/', async () => {
    http.post.mockResolvedValue({ data: { access: 'a', refresh: 'r' } })
    const data = await apiService.login('oussama@example.com', 'pw')
    expect(http.post).toHaveBeenCalledWith('/auth/login/', {
      username: 'oussama@example.com', password: 'pw',
    })
    expect(data).toEqual({ access: 'a', refresh: 'r' })
  })
})

describe('Facturation', () => {
  it('ne propose que les factures ouvertes app_numbering pour un client', async () => {
    http.get.mockResolvedValue({ data: { results: [{ id: 42 }] } })
    const data = await apiService.getOpenInvoicesForContact(5)
    expect(http.get).toHaveBeenCalledWith('/billing/invoices/', {
      params: { contact: 5, status: 'open', app_numbering: 'true', page_size: 100 },
    })
    expect(data).toEqual([{ id: 42 }])
  })

  it('facture des passages via POST invoice_passages', async () => {
    http.post.mockResolvedValue({ data: { invoice_id: 9, invoice_number: '26/000009', count: 2 } })
    const data = await apiService.invoicePassages([1, 2])
    expect(http.post).toHaveBeenCalledWith('/scheduling/appointments/invoice_passages/', {
      appointment_ids: [1, 2], allow_convention_overlap: false,
    })
    expect(data.invoice_number).toBe('26/000009')
  })

  it('confirme un dépassement de quota de convention sur demande', async () => {
    http.post.mockResolvedValue({ data: { invoice_id: 9, invoice_number: '26/000009', count: 1 } })
    await apiService.invoicePassages([3], true)
    expect(http.post).toHaveBeenCalledWith('/scheduling/appointments/invoice_passages/', {
      appointment_ids: [3], allow_convention_overlap: true,
    })
  })
})
