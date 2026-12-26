import React from 'react'
import { ShieldCheck, Sparkles, Wallet } from 'lucide-react'

import LanguageSwitcher from '../common/LanguageSwitcher'
import mizanMark from '../../assets/mizan-mark.svg'

/**
 * Écran d'authentification.
 *
 * Les couleurs sont celles de la marque, reprises du logo : marine profond
 * (#0B1220), dégradé turquoise → or. Le bleu générique de l'interface interne
 * n'a rien à faire ici — c'est le premier écran que voit un client, et le seul
 * où la marque parle avant le produit.
 */
const AuthLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const highlights = [
    {
      icon: Wallet,
      title: 'Facturation conforme',
      text: "Numérotation légale, retenue à la source, TEIF — la comptabilité tunisienne, pas une adaptation.",
    },
    {
      icon: Sparkles,
      title: 'Du terrain à la marge',
      text: "Les passages pointés deviennent des heures, les heures deviennent une rentabilité par chantier.",
    },
    {
      icon: ShieldCheck,
      title: 'Hébergé en Tunisie',
      text: "Vos données et le modèle d'IA restent sur nos machines. Rien ne part chez un tiers.",
    },
  ]

  return (
    <div className="flex min-h-screen bg-white dark:bg-[#0B1220]">
      {/* Panneau de marque */}
      <div className="relative hidden overflow-hidden bg-[#0B1220] lg:flex lg:w-[46%]">
        {/* Halos repris du dégradé du logo : turquoise puis or. */}
        <div
          aria-hidden
          className="pointer-events-none absolute -left-24 -top-24 h-96 w-96 rounded-full bg-[#14B8A6] opacity-20 blur-3xl"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute -bottom-32 -right-16 h-96 w-96 rounded-full bg-[#FFC94A] opacity-15 blur-3xl"
        />

        <div className="relative z-10 flex w-full flex-col justify-between p-12">
          <div className="flex items-center gap-3">
            <img src={mizanMark} alt="" className="h-11 w-11" />
            <div className="leading-tight">
              <p className="text-xl font-extrabold tracking-tight text-white">Mizangestion</p>
              <p className="text-[11px] uppercase tracking-[0.18em] text-[#5EEAD4]">
                ERP de gestion
              </p>
            </div>
          </div>

          <div>
            <h1 className="max-w-md text-3xl font-bold leading-snug text-white">
              Le pilotage complet de votre activité de services.
            </h1>
            <p className="mt-3 max-w-md text-sm leading-relaxed text-slate-400">
              Clients, planning, chantiers, facturation et comptabilité tunisienne —
              dans un seul outil, du terrain jusqu'au bilan.
            </p>

            <ul className="mt-10 space-y-5">
              {highlights.map((item) => (
                <li key={item.title} className="flex gap-3">
                  <span className="mt-0.5 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-white/5 text-[#5EEAD4] ring-1 ring-white/10">
                    <item.icon className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="text-sm font-semibold text-white">{item.title}</p>
                    <p className="mt-0.5 max-w-sm text-xs leading-relaxed text-slate-400">
                      {item.text}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <p className="text-xs text-slate-500">
            © {new Date().getFullYear()} Mizangestion — conçu et hébergé en Tunisie.
          </p>
        </div>
      </div>

      {/* Formulaire */}
      <div className="relative flex flex-1 flex-col justify-center px-5 py-12 sm:px-10 lg:px-16">
        <div className="absolute right-4 top-4">
          <LanguageSwitcher />
        </div>
        <div className="mx-auto w-full max-w-sm">{children}</div>
      </div>
    </div>
  )
}

export default AuthLayout
