import { createNavigationContainerRef } from '@react-navigation/native';

// Référence de navigation globale : permet de naviguer depuis l'extérieur d'un
// écran (ex. handler de tap sur une notification push) vers une conversation.
export const navigationRef = createNavigationContainerRef();

export function navigate(name: string, params?: any) {
  if (navigationRef.isReady()) {
    // @ts-ignore — noms de routes typés dynamiquement.
    navigationRef.navigate(name, params);
  }
}
