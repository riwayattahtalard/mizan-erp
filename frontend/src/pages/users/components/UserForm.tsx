import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Save, ArrowLeft } from 'lucide-react'

import { UserFormData } from '../../../types/user'
import { apiService } from '../../../services/api'
import { useAppSelector } from '../../../store'
import { MODULES } from '../../../config/modules'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

const UserForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const isEditing = Boolean(id)
  const { currentCompany } = useAppSelector((state) => state.company)

  // Rôle à attribuer dans la société courante, créé juste après la création du compte.
  const [companyRole, setCompanyRole] = useState<string>('user')
  // Sections autorisées (permissions par section). [] = sélection en cours ; on
  // envoie la liste telle quelle (null si admin = accès total).
  const [selectedModules, setSelectedModules] = useState<string[]>(MODULES.map(m => m.key))
  // Id du rôle de l'utilisateur dans la société courante (pour l'édition).
  const [roleId, setRoleId] = useState<number | null>(null)
  const toggleModule = (key: string) =>
    setSelectedModules(prev => prev.includes(key) ? prev.filter(k => k !== key) : [...prev, key])

  const [formData, setFormData] = useState<UserFormData>({
    username: '',
    email: '',
    first_name: '',
    last_name: '',
    phone: '',
    region: '',
    city: '',
    is_active: true,
    is_staff: false,
    is_superuser: false,
    password: '',
    confirm_password: ''
  })

  const [errors, setErrors] = useState<Record<string, string>>({})

  // Fetch user data for editing
  const { data: user, isLoading } = useQuery({
    queryKey: ['user', id],
    queryFn: () => apiService.getUser(Number(id)),
    enabled: isEditing,
  })

  // Update form data when user data is loaded
  useEffect(() => {
    if (user) {
      setFormData({
        username: user.username || '',
        email: user.email || '',
        first_name: user.first_name || '',
        last_name: user.last_name || '',
        phone: user.phone || '',
        region: (user as any).region || '',
        city: (user as any).city || '',
        is_active: user.is_active || true,
        is_staff: user.is_staff || false,
        is_superuser: user.is_superuser || false,
        password: '',
        confirm_password: ''
      })
      // Charge le rôle + sections de l'utilisateur dans la société courante.
      const r = (user.company_roles || []).find((cr: any) => cr.company === currentCompany?.id)
      if (r) {
        setRoleId(r.id)
        setCompanyRole(r.role)
        setSelectedModules(r.allowed_modules == null ? MODULES.map(m => m.key) : r.allowed_modules)
      }
    }
  }, [user, currentCompany?.id])

  // Crée ou met à jour le rôle + sections de l'utilisateur dans la société courante.
  const persistRole = async (userId: number) => {
    if (!companyRole || !currentCompany?.id) return
    const allowed_modules = ['super_admin', 'company_admin'].includes(companyRole) ? null : selectedModules
    if (roleId) {
      await apiService.patch(`/auth/roles/${roleId}/`, { role: companyRole, allowed_modules })
    } else {
      await apiService.post('/auth/roles/', { user: userId, company: currentCompany.id, role: companyRole, allowed_modules })
    }
  }

  // Create mutation
  const createMutation = useMutation({
    mutationFn: (data: UserFormData) => apiService.createUser(data),
    onSuccess: async (createdUser: any) => {
      if (createdUser?.id) {
        try { await persistRole(createdUser.id) }
        catch (e) { toast.error(t('users.form.roleAssignFailed')) }
      }
      queryClient.invalidateQueries({ queryKey: ['users'] })
      queryClient.invalidateQueries({ queryKey: ['roles'] })
      toast.success(t('users.messages.createSuccess'))
      navigate('/users')
    },
    onError: (error: any) => {
      console.error('Error creating user:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      toast.error(error.response?.data?.message || t('users.errors.createFailed'))
    }
  })

  // Update mutation
  const updateMutation = useMutation({
    mutationFn: (data: UserFormData) => apiService.updateUser(Number(id), data),
    onSuccess: async () => {
      try { await persistRole(Number(id)) }
      catch (e) { toast.error(t('users.form.sectionsSaveFailed')) }
      queryClient.invalidateQueries({ queryKey: ['users'] })
      queryClient.invalidateQueries({ queryKey: ['user', id] })
      toast.success(t('users.messages.updateSuccess'))
      navigate('/users')
    },
    onError: (error: any) => {
      console.error('Error updating user:', error)
      if (error.response?.data) {
        setErrors(error.response.data)
      }
      toast.error(error.response?.data?.message || t('users.errors.updateFailed'))
    }
  })

  const handleInputChange = (field: keyof UserFormData, value: any) => {
    setFormData(prev => ({ ...prev, [field]: value }))
    // Clear error when user starts typing
    if (errors[field]) {
      setErrors(prev => ({ ...prev, [field]: '' }))
    }
  }

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {}

    if (!formData.username.trim()) {
      newErrors.username = t('users.validation.usernameRequired')
    }
    if (!formData.email.trim()) {
      newErrors.email = t('users.validation.emailRequired')
    } else if (!/\S+@\S+\.\S+/.test(formData.email)) {
      newErrors.email = t('users.validation.emailInvalid')
    }
    if (!formData.first_name.trim()) {
      newErrors.first_name = t('users.validation.firstNameRequired')
    }
    if (!formData.last_name.trim()) {
      newErrors.last_name = t('users.validation.lastNameRequired')
    }
    
    // À la création le mot de passe est requis ; en édition seulement s'il est saisi.
    if (!isEditing && !formData.password) {
      newErrors.password = t('users.validation.passwordRequired')
    }
    if (formData.password) {
      if (formData.password.length < 8) {
        newErrors.password = t('users.validation.passwordTooShort')
      }
      if (formData.password !== formData.confirm_password) {
        newErrors.confirm_password = t('users.validation.passwordMismatch')
      }
    }

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    
    if (!validateForm()) {
      return
    }

    // Remove password fields if editing and password is empty
    const submitData = { ...formData }
    if (isEditing && !submitData.password) {
      delete submitData.password
      delete submitData.confirm_password
    }

    if (isEditing) {
      updateMutation.mutate(submitData)
    } else {
      createMutation.mutate(submitData)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  const isSubmitting = createMutation.isPending || updateMutation.isPending

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center space-x-4">
        <Button
          variant="outline"
          onClick={() => navigate('/users')}
          className="flex items-center"
        >
          <ArrowLeft className="h-4 w-4 mr-2" />
          {t('common.back')}
        </Button>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            {isEditing ? t('users.editUser') : t('users.createUser')}
          </h1>
          <p className="text-gray-600">
            {isEditing 
              ? t('users.editDescription') 
              : t('users.createDescription')
            }
          </p>
        </div>
      </div>

      {/* Form */}
      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Basic Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('users.basicInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('users.fields.username')}
                value={formData.username}
                onChange={(e) => handleInputChange('username', e.target.value)}
                error={errors.username}
                required
              />
              <Input
                label={t('users.fields.email')}
                type="email"
                value={formData.email}
                onChange={(e) => handleInputChange('email', e.target.value)}
                error={errors.email}
                required
              />
            </div>
            
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Input
                label={t('users.fields.firstName')}
                value={formData.first_name}
                onChange={(e) => handleInputChange('first_name', e.target.value)}
                error={errors.first_name}
                required
              />
              <Input
                label={t('users.fields.lastName')}
                value={formData.last_name}
                onChange={(e) => handleInputChange('last_name', e.target.value)}
                error={errors.last_name}
                required
              />
            </div>
            
            <Input
              label={t('users.fields.phone')}
              type="tel"
              value={formData.phone}
              onChange={(e) => handleInputChange('phone', e.target.value)}
              error={errors.phone}
            />

            {/* Zone de rattachement de l'équipe (indicatif, non verrouillant) */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label={t('users.fields.region', 'Région (équipe)')}
                value={formData.region || ''}
                onChange={(e) => handleInputChange('region', e.target.value)}
                placeholder="Ben Arous, Sfax, Djerba…"
              />
              <Input
                label={t('users.fields.city', 'Ville (équipe)')}
                value={formData.city || ''}
                onChange={(e) => handleInputChange('city', e.target.value)}
                placeholder="Tunis, Sfax…"
              />
            </div>

            {/* Rôle dans la société */}
            <div>
              <label className="label">{t('users.form.companyRole')}</label>
              <select
                value={companyRole}
                onChange={(e) => setCompanyRole(e.target.value)}
                className="input"
              >
                <option value="">{t('users.form.companyRoleNone')}</option>
                <option value="viewer">{t('userRoles.roles.viewer')}</option>
                <option value="user">{t('userRoles.roles.user')}</option>
                <option value="agent">{t('userRoles.roles.agent')}</option>
                <option value="manager">{t('userRoles.roles.manager')}</option>
                <option value="company_admin">{t('userRoles.roles.company_admin')}</option>
              </select>
              <p className="text-xs text-gray-400 mt-1">
                {t('users.form.companyRoleHint', { company: currentCompany?.name || t('users.form.currentCompany') })}
              </p>
            </div>
          </div>
        </div>

        {/* Permissions par section — hors rôles admin (accès total) */}
        {!['super_admin', 'company_admin'].includes(companyRole) && (
          <div className="card">
            <div className="card-header flex items-center justify-between">
              <h3 className="text-lg font-medium">{t('users.form.accessibleSections')}</h3>
              <div className="flex gap-3 text-xs">
                <button type="button" onClick={() => setSelectedModules(MODULES.map(m => m.key))} className="text-brand-600 hover:underline">{t('users.form.checkAll')}</button>
                <button type="button" onClick={() => setSelectedModules([])} className="text-gray-500 hover:underline">{t('users.form.uncheckAll')}</button>
              </div>
            </div>
            <div className="card-content">
              <p className="text-xs text-gray-400 mb-3">{t('users.form.sectionsHint')}</p>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                {MODULES.map((m) => (
                  <label key={m.key} className="flex items-center gap-2 px-3 py-2 rounded-lg border border-gray-200 hover:bg-gray-50 cursor-pointer text-sm">
                    <input
                      type="checkbox"
                      checked={selectedModules.includes(m.key)}
                      onChange={() => toggleModule(m.key)}
                    />
                    {m.label}
                  </label>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Mot de passe — réinitialisation possible en édition */}
        <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium">
                {isEditing ? t('users.changePassword') : t('users.password')}
              </h3>
            </div>
            <div className="card-content space-y-4">
              {isEditing && (
                <p className="text-xs text-gray-400">{t('users.form.passwordEditHint')}</p>
              )}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <Input
                  label={t('users.fields.password')}
                  type="password"
                  value={formData.password}
                  onChange={(e) => handleInputChange('password', e.target.value)}
                  error={errors.password}
                  required={!isEditing}
                />
                <Input
                  label={t('users.fields.confirmPassword')}
                  type="password"
                  value={formData.confirm_password}
                  onChange={(e) => handleInputChange('confirm_password', e.target.value)}
                  error={errors.confirm_password}
                  required={!isEditing}
                />
              </div>
            </div>
          </div>

        {/* Statut du compte */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('users.form.accountStatus')}</h3>
          </div>
          <div className="card-content">
            <label className="flex items-center">
              <input
                type="checkbox"
                checked={formData.is_active}
                onChange={(e) => handleInputChange('is_active', e.target.checked)}
                className="mr-2"
              />
              {t('users.fields.isActive')}
            </label>
            <p className="text-xs text-gray-400 mt-1">{t('users.form.accountStatusHint')}</p>
          </div>
        </div>

        {/* Form Actions */}
        <div className="flex items-center justify-end space-x-4 pt-6 border-t border-gray-200">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate('/users')}
            disabled={isSubmitting}
          >
            {t('common.cancel')}
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={isSubmitting}
            className="flex items-center"
          >
            {isSubmitting ? (
              <LoadingSpinner size="sm" className="mr-2" />
            ) : (
              <Save className="h-4 w-4 mr-2" />
            )}
            {isEditing ? t('common.update') : t('common.create')}
          </Button>
        </div>
      </form>
    </div>
  )
}

export default UserForm
