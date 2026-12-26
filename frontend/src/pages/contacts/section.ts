// Trois vues de la même table Contact, choisies par l'URL :
//  /entreprises  -> personnes morales (is_company = true)
//  /particuliers -> personnes physiques (is_company = false)
//  /contacts     -> tout le portefeuille
export type ContactSection = 'company' | 'individual' | 'all'

export const contactSection = (pathname: string): { section: ContactSection; basePath: string } => {
  if (pathname.startsWith('/entreprises')) return { section: 'company', basePath: '/entreprises' }
  if (pathname.startsWith('/particuliers')) return { section: 'individual', basePath: '/particuliers' }
  return { section: 'all', basePath: '/contacts' }
}
