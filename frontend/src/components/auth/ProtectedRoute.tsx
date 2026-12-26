import React, { useEffect, useRef } from 'react'
import { Navigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'

import { useAppSelector, useAppDispatch } from '../../store'
import { loginSuccess, logout, updateUser } from '../../store/slices/authSlice'
import apiService from '../../services/api'
import LoadingSpinner from '../ui/LoadingSpinner'

interface ProtectedRouteProps {
  children: React.ReactNode
}

const ProtectedRoute: React.FC<ProtectedRouteProps> = ({ children }) => {
  const dispatch = useAppDispatch()
  const { isAuthenticated, token, user, isLoading: authLoading } = useAppSelector((state) => state.auth)

  // Verify token and get user data if authenticated
  const { data: userData, isLoading: userLoading, error } = useQuery({
    queryKey: ['currentUser'],
    queryFn: () => apiService.getCurrentUser(),
    // Toujours récupéré quand authentifié : enrichit l'utilisateur avec ses
    // permissions par section (allowed_modules) pour la société active.
    enabled: isAuthenticated && !!token,
    retry: false,
  })

  // N'applique chaque profil reçu qu'une seule fois (évite la boucle de rendu :
  // updateUser modifie `user`, donc `user` ne doit pas piloter cet effet).
  const appliedRef = useRef<any>(null)
  useEffect(() => {
    if (!userData || appliedRef.current === userData) return
    appliedRef.current = userData
    if (!user) {
      dispatch(loginSuccess({
        user: userData,
        token: token!,
        refreshToken: localStorage.getItem('refreshToken')!,
      }))
    } else {
      dispatch(updateUser(userData))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userData, dispatch])

  useEffect(() => {
    if (error) {
      dispatch(logout())
    }
  }, [error, dispatch])

  // Don't redirect during initial authentication loading
  if (authLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  // Only redirect to login if we're clearly not authenticated
  if (!isAuthenticated || !token) {
    return <Navigate to="/login" replace />
  }

  // Show loading while fetching user data
  if (userLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error) {
    return <Navigate to="/login" replace />
  }

  return <>{children}</>
}

export default ProtectedRoute
