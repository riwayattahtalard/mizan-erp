import React from 'react'
import { Routes, Route } from 'react-router-dom'

import ContactsList from './components/ContactsList'
import ContactForm from './components/ContactForm'
import ContactDetail from './components/ContactDetail'

const ContactsPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<ContactsList />} />
      <Route path="new" element={<ContactForm />} />
      <Route path=":id" element={<ContactDetail />} />
      <Route path=":id/edit" element={<ContactForm />} />
    </Routes>
  )
}

export default ContactsPage
