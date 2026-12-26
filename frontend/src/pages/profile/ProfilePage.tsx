import React, { useState, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'react-hot-toast'
// Temporary icon replacements - will fix Heroicons later
const UserIcon = ({ className }: { className?: string }) => <span className={className}>👤</span>
const CameraIcon = ({ className }: { className?: string }) => <span className={className}>📷</span>
const PencilIcon = ({ className }: { className?: string }) => <span className={className}>✏️</span>
const CheckIcon = ({ className }: { className?: string }) => <span className={className}>✅</span>
const XMarkIcon = ({ className }: { className?: string }) => <span className={className}>❌</span>
const EyeIcon = ({ className }: { className?: string }) => <span className={className}>👁️</span>
const EyeSlashIcon = ({ className }: { className?: string }) => <span className={className}>🙈</span>
import { UserProfile, ProfileFormData, PROFILE_VISIBILITY_OPTIONS } from '../../types/user'
import { apiService } from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

const ProfilePage: React.FC = () => {
  const { t } = useTranslation()
  const fileInputRef = useRef<HTMLInputElement>(null)
  
  const [profile, setProfile] = useState<UserProfile | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [editing, setEditing] = useState(false)
  const [formData, setFormData] = useState<ProfileFormData>({
    first_name: '',
    last_name: '',
    email: '',
    phone: '',
    profile_visibility: 'company'
  })
  const [errors, setErrors] = useState<Record<string, string>>({})

  useEffect(() => {
    loadProfile()
  }, [])

  const loadProfile = async () => {
    try {
      setLoading(true)
      const data = await apiService.getUserProfile()
      setProfile(data)
      setFormData({
        first_name: data.first_name || '',
        last_name: data.last_name || '',
        email: data.email || '',
        phone: data.phone || '',
        profile_visibility: data.profile_visibility || 'company'
      })
    } catch (error) {
      console.error('Error loading profile:', error)
      toast.error(t('profile.loadError'))
    } finally {
      setLoading(false)
    }
  }

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value } = e.target
    setFormData(prev => ({ ...prev, [name]: value }))
    if (errors[name]) {
      setErrors(prev => ({ ...prev, [name]: '' }))
    }
  }

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {}

    if (!formData.first_name.trim()) {
      newErrors.first_name = t('profile.validation.firstNameRequired')
    }

    if (!formData.last_name.trim()) {
      newErrors.last_name = t('profile.validation.lastNameRequired')
    }

    if (!formData.email.trim()) {
      newErrors.email = t('profile.validation.emailRequired')
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(formData.email)) {
      newErrors.email = t('profile.validation.emailInvalid')
    }

    if (formData.phone && !/^[\+]?[0-9\s\-\(\)]+$/.test(formData.phone)) {
      newErrors.phone = t('profile.validation.phoneInvalid')
    }

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }

  const handleSave = async () => {
    if (!validateForm()) return

    try {
      setSaving(true)
      const updatedProfile = await apiService.updateUserProfile(formData)
      setProfile(updatedProfile)
      setEditing(false)
      toast.success(t('profile.updateSuccess'))
    } catch (error: any) {
      console.error('Error updating profile:', error)
      if (error.response?.data) {
        const serverErrors = error.response.data
        setErrors(serverErrors)
      }
      toast.error(t('profile.updateError'))
    } finally {
      setSaving(false)
    }
  }

  const handleCancel = () => {
    if (profile) {
      setFormData({
        first_name: profile.first_name || '',
        last_name: profile.last_name || '',
        email: profile.email || '',
        phone: profile.phone || '',
        profile_visibility: profile.profile_visibility || 'company'
      })
    }
    setEditing(false)
    setErrors({})
  }

  const handleAvatarClick = () => {
    fileInputRef.current?.click()
  }

  const handleAvatarChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return

    // Validate file size (5MB max)
    if (file.size > 5 * 1024 * 1024) {
      toast.error(t('profile.avatar.sizeError'))
      return
    }

    // Validate file type
    const allowedTypes = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
    if (!allowedTypes.includes(file.type)) {
      toast.error(t('profile.avatar.typeError'))
      return
    }

    try {
      setUploading(true)
      const updatedProfile = await apiService.uploadAvatar(file)
      setProfile(updatedProfile)
      toast.success(t('profile.avatar.uploadSuccess'))
    } catch (error) {
      console.error('Error uploading avatar:', error)
      toast.error(t('profile.avatar.uploadError'))
    } finally {
      setUploading(false)
    }
  }

  if (loading) {
    return (
      <div className="flex justify-center items-center min-h-screen">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (!profile) {
    return (
      <div className="flex justify-center items-center min-h-screen">
        <div className="text-center">
          <p className="text-gray-500 dark:text-gray-400">{t('profile.notFound')}</p>
        </div>
      </div>
    )
  }

  return (
    <div className="max-w-4xl mx-auto p-6">
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
        {/* Header */}
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-2xl font-semibold text-gray-900 dark:text-white">
                {t('profile.title')}
              </h1>
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                {t('profile.subtitle')}
              </p>
            </div>
            <div className="flex items-center space-x-3">
              {editing ? (
                <>
                  <button
                    onClick={handleCancel}
                    disabled={saving}
                    className="btn btn-secondary"
                  >
                    <XMarkIcon className="h-4 w-4 mr-2" />
                    {t('common.cancel')}
                  </button>
                  <button
                    onClick={handleSave}
                    disabled={saving}
                    className="btn btn-primary"
                  >
                    {saving ? (
                      <LoadingSpinner size="sm" className="mr-2" />
                    ) : (
                      <CheckIcon className="h-4 w-4 mr-2" />
                    )}
                    {t('common.save')}
                  </button>
                </>
              ) : (
                <button
                  onClick={() => setEditing(true)}
                  className="btn btn-primary"
                >
                  <PencilIcon className="h-4 w-4 mr-2" />
                  {t('profile.edit')}
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Content */}
        <div className="p-6">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
            {/* Avatar Section */}
            <div className="lg:col-span-1">
              <div className="text-center">
                <div className="relative inline-block">
                  <div className="w-32 h-32 rounded-full overflow-hidden bg-gray-100 dark:bg-gray-700 border-4 border-white dark:border-gray-800 shadow-lg">
                    {profile.avatar_url ? (
                      <img
                        src={profile.avatar_url}
                        alt={profile.full_name}
                        className="w-full h-full object-cover"
                      />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center bg-gray-200">
                        <UserIcon className="h-16 w-16 text-gray-400" />
                      </div>
                    )}
                  </div>
                  <button
                    onClick={handleAvatarClick}
                    disabled={uploading}
                    className="absolute bottom-0 right-0 bg-brand-600 hover:bg-brand-700 text-white p-2 rounded-full shadow-lg transition-colors"
                  >
                    {uploading ? (
                      <LoadingSpinner size="sm" />
                    ) : (
                      <CameraIcon className="h-4 w-4" />
                    )}
                  </button>
                </div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  onChange={handleAvatarChange}
                  className="hidden"
                />
                <h3 className="mt-4 text-lg font-medium text-gray-900 dark:text-white">
                  {profile.full_name}
                </h3>
                <p className="text-sm text-gray-500 dark:text-gray-400">@{profile.username}</p>
              </div>
            </div>

            {/* Profile Form */}
            <div className="lg:col-span-2">
              <div className="space-y-6">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                      {t('profile.firstName')}
                    </label>
                    {editing ? (
                      <input
                        type="text"
                        name="first_name"
                        value={formData.first_name}
                        onChange={handleInputChange}
                        className={`input ${errors.first_name ? 'border-red-500' : ''}`}
                        placeholder={t('profile.firstNamePlaceholder')}
                      />
                    ) : (
                      <p className="text-gray-900 dark:text-white">{profile.first_name || '-'}</p>
                    )}
                    {errors.first_name && (
                      <p className="text-red-500 text-sm mt-1">{errors.first_name}</p>
                    )}
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                      {t('profile.lastName')}
                    </label>
                    {editing ? (
                      <input
                        type="text"
                        name="last_name"
                        value={formData.last_name}
                        onChange={handleInputChange}
                        className={`input ${errors.last_name ? 'border-red-500' : ''}`}
                        placeholder={t('profile.lastNamePlaceholder')}
                      />
                    ) : (
                      <p className="text-gray-900 dark:text-white">{profile.last_name || '-'}</p>
                    )}
                    {errors.last_name && (
                      <p className="text-red-500 text-sm mt-1">{errors.last_name}</p>
                    )}
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                    {t('profile.email')}
                  </label>
                  {editing ? (
                    <input
                      type="email"
                      name="email"
                      value={formData.email}
                      onChange={handleInputChange}
                      className={`input ${errors.email ? 'border-red-500' : ''}`}
                      placeholder={t('profile.emailPlaceholder')}
                    />
                  ) : (
                    <p className="text-gray-900 dark:text-white">{profile.email || '-'}</p>
                  )}
                  {errors.email && (
                    <p className="text-red-500 text-sm mt-1">{errors.email}</p>
                  )}
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                    {t('profile.phone')}
                  </label>
                  {editing ? (
                    <input
                      type="tel"
                      name="phone"
                      value={formData.phone}
                      onChange={handleInputChange}
                      className={`input ${errors.phone ? 'border-red-500' : ''}`}
                      placeholder={t('profile.phonePlaceholder')}
                    />
                  ) : (
                    <p className="text-gray-900 dark:text-white">{profile.phone || '-'}</p>
                  )}
                  {errors.phone && (
                    <p className="text-red-500 text-sm mt-1">{errors.phone}</p>
                  )}
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                    {t('profile.visibility')}
                  </label>
                  {editing ? (
                    <select
                      name="profile_visibility"
                      value={formData.profile_visibility}
                      onChange={handleInputChange}
                      className="input"
                    >
                      {PROFILE_VISIBILITY_OPTIONS.map(option => (
                        <option key={option.value} value={option.value}>
                          {t(`profile.visibilityOptions.${option.value}`)}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <div className="flex items-center">
                      {profile.profile_visibility === 'public' ? (
                        <EyeIcon className="h-4 w-4 text-green-500 mr-2" />
                      ) : (
                        <EyeSlashIcon className="h-4 w-4 text-gray-500 mr-2" />
                      )}
                      <span className="text-gray-900 dark:text-white">
                        {t(`profile.visibilityOptions.${profile.profile_visibility}`)}
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

export default ProfilePage
