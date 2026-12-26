import React from 'react'
import { Routes, Route } from 'react-router-dom'

import ArticlesList from './components/ArticlesList'
import ArticleForm from './components/ArticleForm'
import ArticleDetail from './components/ArticleDetail'

const ArticlesPage: React.FC = () => {
  return (
    <Routes>
      <Route index element={<ArticlesList />} />
      <Route path="new" element={<ArticleForm />} />
      <Route path=":id" element={<ArticleDetail />} />
      <Route path=":id/edit" element={<ArticleForm />} />
    </Routes>
  )
}

export default ArticlesPage