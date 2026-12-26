import React from 'react'
import { Routes, Route } from 'react-router-dom'

import CompaniesList from './CompaniesList'
import CompanyForm from './CompanyForm'
import CompanyDetail from './CompanyDetail'
import CompanyPdfSettings from './CompanyPdfSettings'

const CompaniesPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<CompaniesList />} />
      <Route path="new" element={<CompanyForm />} />
      <Route path=":id" element={<CompanyDetail />} />
      <Route path=":id/edit" element={<CompanyForm />} />
      <Route path=":id/pdf" element={<CompanyPdfSettings />} />
    </Routes>
  )
}

export default CompaniesPage
