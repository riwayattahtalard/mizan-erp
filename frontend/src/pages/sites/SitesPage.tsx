import React from 'react'
import { Routes, Route } from 'react-router-dom'

import SitesList from './components/SitesList'
import SiteForm from './components/SiteForm'
import SiteDetail from './components/SiteDetail'

const SitesPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<SitesList />} />
      <Route path="new" element={<SiteForm />} />
      <Route path=":id" element={<SiteDetail />} />
      <Route path=":id/edit" element={<SiteForm />} />
    </Routes>
  )
}

export default SitesPage
