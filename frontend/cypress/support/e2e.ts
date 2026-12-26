import './commands'

/**
 * Une exception JavaScript non rattrapée est un vrai défaut : la page se vide
 * pour l'utilisateur. On la laisse donc faire échouer le test — à deux
 * exceptions près, qui ne cassent rien à l'écran et pollueraient chaque test :
 *
 *  - ResizeObserver loop… : bruit connu de Chrome sur les grilles/graphiques ;
 *  - les coupures de WebSocket, quand la messagerie se reconnecte.
 */
const BRUIT_CONNU = [
  'ResizeObserver loop',
  'WebSocket is closed before the connection is established',
]

Cypress.on('uncaught:exception', (err) => {
  if (BRUIT_CONNU.some((motif) => err.message.includes(motif))) return false
  return true
})
