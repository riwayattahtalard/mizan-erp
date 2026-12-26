import React from 'react'
import { Routes, Route } from 'react-router-dom'

// Les entreprises sont des Contacts (is_company=true). On réutilise exactement
// les mêmes composants que la page Contacts pour avoir un design identique et
// conserver toutes les données (conventions, sites, fiscal, etc.). Le contexte
// (entreprise vs personne) est détecté automatiquement via l'URL (/entreprises).
import ContactsList from '../contacts/components/ContactsList'
import ContactForm from '../contacts/components/ContactForm'
import ContactDetail from '../contacts/components/ContactDetail'

const EntreprisesPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<ContactsList />} />
      <Route path="new" element={<ContactForm />} />
      <Route path=":id" element={<ContactDetail />} />
      <Route path=":id/edit" element={<ContactForm />} />
    </Routes>
  )
}

export default EntreprisesPage
