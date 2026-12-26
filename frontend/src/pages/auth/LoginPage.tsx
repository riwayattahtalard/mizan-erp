import React, { useState } from 'react'
import { useForm } from 'react-hook-form'
import { yupResolver } from '@hookform/resolvers/yup'
import * as yup from 'yup'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { Eye, EyeOff, Loader2, Lock, Mail, ShieldCheck } from 'lucide-react'

import { useAppDispatch } from '../../store'
import { loginStart, loginSuccess, loginFailure } from '../../store/slices/authSlice'
import { setLanguage } from '../../store/slices/uiSlice'
import mizanMark from '../../assets/mizan-mark.svg'
import { setCurrentCompany, setCompanies } from '../../store/slices/companySlice'
import apiService from '../../services/api'
import i18nInstance, { apiLangToUi } from '../../i18n'
import { landingHref } from '../../config/modules'

interface LoginFormData {
  email: string
  password: string
  // Optionnel : la case est décochée par défaut et yup laisse le champ absent.
  rememberMe?: boolean
}

const LoginPage: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const dispatch = useAppDispatch()
  const [showPassword, setShowPassword] = useState(false)

  const schema = yup.object({
    email: yup
      .string()
      .email(t('validation.email'))
      .required(t('validation.required')),
    password: yup
      .string()
      .min(6, t('validation.minLength', { min: 6 }))
      .required(t('validation.required')),
    rememberMe: yup.boolean(),
  })

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<LoginFormData>({
    resolver: yupResolver(schema),
    defaultValues: {
      rememberMe: false,
    },
  })

  const loginMutation = useMutation({
    mutationFn: ({ email, password }: { email: string; password: string }) =>
      apiService.login(email, password),
    onMutate: () => {
      dispatch(loginStart())
    },
    onSuccess: (data) => {
      dispatch(loginSuccess({
        user: data.user,
        token: data.access,
        refreshToken: data.refresh,
      }))

      // Applique la langue enregistrée dans le compte de l'utilisateur.
      if (data.user?.language) {
        const uiLang = apiLangToUi(data.user.language)
        dispatch(setLanguage(uiLang))
        i18nInstance.changeLanguage(uiLang)
      }

      // Set available companies
      if (data.available_companies) {
        dispatch(setCompanies(data.available_companies))

        // Même règle qu'au rechargement : on revient sur la société que
        // l'utilisateur avait quittée. Le `find` protège le cas d'un autre
        // utilisateur sur le même navigateur — la société mémorisée ne
        // figurant pas dans SES sociétés, on retombe sur sa société par défaut.
        const memorisee = localStorage.getItem('currentCompanyId')
        const choisie =
          (memorisee && data.available_companies.find(
            (c: any) => c.id === parseInt(memorisee, 10))) ||
          data.available_companies.find((c: any) => c.id === data.user.default_company) ||
          data.available_companies[0]
        if (choisie) {
          dispatch(setCurrentCompany(choisie))
        }
      }

      toast.success(t('auth.loginSuccess'))
      // Dirige vers la première section accessible (le Tableau de bord peut être
      // interdit selon les permissions). Le profil complet chargé ensuite par
      // ProtectedRoute affinera la redirection si besoin.
      navigate(landingHref(data.user))
    },
    onError: (error: any) => {
      const message = error.response?.data?.detail || t('auth.invalidCredentials')
      dispatch(loginFailure(message))
      toast.error(message)
    },
  })

  const onSubmit = (data: LoginFormData) => {
    loginMutation.mutate({
      email: data.email,
      password: data.password,
    })
  }

  return (
    <div>
      {/* La marque n'apparaît ici qu'en dessous de lg : à gauche sur grand écran,
          le panneau de marque la porte déjà. */}
      <div className="mb-8 flex items-center gap-3 lg:hidden">
        <img src={mizanMark} alt="" className="h-10 w-10" />
        <div className="leading-tight">
          <p className="text-lg font-extrabold tracking-tight text-gray-900 dark:text-white">Mizangestion</p>
          <p className="text-[10px] uppercase tracking-[0.18em] text-teal-600">ERP de gestion</p>
        </div>
      </div>

      <h2 className="text-2xl font-bold tracking-tight text-gray-900 dark:text-white">
        {t('auth.signIn')}
      </h2>
      <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
        Connectez-vous à votre espace de gestion.
      </p>

      <form onSubmit={handleSubmit(onSubmit)} className="mt-8 space-y-5">
        <div>
          <label className="mb-1.5 block text-sm font-medium text-gray-700 dark:text-gray-300">
            {t('auth.email')}
          </label>
          <div className="relative">
            <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              {...register('email')}
              type="email"
              autoComplete="email"
              placeholder="vous@societe.tn"
              className="w-full rounded-lg border border-gray-300 bg-white py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-colors placeholder:text-gray-400 focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-500/20 dark:border-gray-700 dark:bg-gray-900 dark:text-white"
            />
          </div>
          {errors.email && (
            <p className="mt-1.5 text-xs text-red-600">{errors.email.message}</p>
          )}
        </div>

        <div>
          <label className="mb-1.5 block text-sm font-medium text-gray-700 dark:text-gray-300">
            {t('auth.password')}
          </label>
          <div className="relative">
            <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              {...register('password')}
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              placeholder="••••••••"
              className="w-full rounded-lg border border-gray-300 bg-white py-2.5 pl-10 pr-10 text-sm text-gray-900 transition-colors placeholder:text-gray-400 focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-500/20 dark:border-gray-700 dark:bg-gray-900 dark:text-white"
            />
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? 'Masquer le mot de passe' : 'Afficher le mot de passe'}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 transition-colors hover:text-gray-600"
            >
              {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
          {errors.password && (
            <p className="mt-1.5 text-xs text-red-600">{errors.password.message}</p>
          )}
        </div>

        <div className="flex items-center justify-between">
          <label className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-400">
            <input
              {...register('rememberMe')}
              type="checkbox"
              className="h-4 w-4 rounded border-gray-300 text-teal-600 focus:ring-teal-500"
            />
            {t('auth.rememberMe')}
          </label>
          <button
            type="button"
            onClick={() => toast('Contactez votre administrateur pour réinitialiser votre mot de passe.')}
            className="text-sm font-medium text-teal-600 transition-colors hover:text-teal-700"
          >
            {t('auth.forgotPassword')}
          </button>
        </div>

        <button
          type="submit"
          disabled={loginMutation.isPending}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#0B1220] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-all hover:bg-[#16213a] focus:outline-none focus:ring-2 focus:ring-teal-500/40 focus:ring-offset-2 disabled:opacity-60"
        >
          {loginMutation.isPending && (
            <Loader2 className="h-4 w-4 animate-spin" />
          )}
          {t('auth.signIn')}
        </button>
      </form>

      <p className="mt-8 flex items-center justify-center gap-1.5 text-xs text-gray-400">
        <ShieldCheck className="h-3.5 w-3.5" />
        Connexion chiffrée — données hébergées en Tunisie.
      </p>
      <p className="mt-2 flex items-center justify-center gap-1.5 text-xs text-gray-400">
        Contactez-nous : +33758851116
      </p>
    </div>
  )
}

export default LoginPage
