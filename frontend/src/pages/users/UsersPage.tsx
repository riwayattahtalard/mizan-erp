import React from 'react'
import { Routes, Route } from 'react-router-dom'

import UsersList from './components/UsersList'
import UserForm from './components/UserForm'
import UserDetail from './components/UserDetail'

const UsersPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<UsersList />} />
      <Route path="new" element={<UserForm />} />
      <Route path=":id" element={<UserDetail />} />
      <Route path=":id/edit" element={<UserForm />} />
    </Routes>
  )
}

export default UsersPage
