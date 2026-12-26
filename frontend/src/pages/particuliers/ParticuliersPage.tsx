import React from 'react'
import { Routes, Route } from 'react-router-dom'

// Les particuliers sont des Contacts (is_company=false). Mêmes composants que
// Entreprises et Contacts, pour garder un design et des données identiques. Le contexte
// est déduit de l'URL (/particuliers), voir contacts/section.ts.
import ContactsList from '../contacts/components/ContactsList'
import ContactForm from '../contacts/components/ContactForm'
import ContactDetail from '../contacts/components/ContactDetail'

const ParticuliersPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<ContactsList />} />
      <Route path="new" element={<ContactForm />} />
      <Route path=":id" element={<ContactDetail />} />
      <Route path=":id/edit" element={<ContactForm />} />
    </Routes>
  )
}

export default ParticuliersPage
