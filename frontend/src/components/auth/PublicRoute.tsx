import React from 'react'
import { Navigate } from 'react-router-dom'

import { useAppSelector } from '../../store'
import { landingHref } from '../../config/modules'

interface PublicRouteProps {
  children: React.ReactNode
}

const PublicRoute: React.FC<PublicRouteProps> = ({ children }) => {
  const { isAuthenticated, user } = useAppSelector((state) => state.auth)

  if (isAuthenticated) {
    return <Navigate to={landingHref(user as any)} replace />
  }

  return <>{children}</>
}

export default PublicRoute
