import { useCallback } from 'react';
import { AppState } from 'react-native';
import { useFocusEffect } from '@react-navigation/native';

/**
 * Recharge automatiquement les données d'un écran, sans que l'utilisateur ait à
 * tirer pour actualiser :
 *  - immédiatement à chaque prise de focus (changement d'onglet, retour arrière)
 *    et à chaque changement de `load` (ex. filtre/plage de dates modifié) ;
 *  - à intervalle régulier tant que l'écran reste affiché (polling léger) ;
 *  - au retour de l'application au premier plan.
 *
 * `load` doit être mémoïsé (useCallback) : l'effet se ré-arme quand son identité
 * change, ce qui déclenche un rechargement immédiat avec les nouveaux paramètres.
 *
 * `load` reçoit `silent` : les rafraîchissements de fond (polling, retour au
 * premier plan) le passent à `true` pour NE PAS afficher le spinner de
 * pull-to-refresh ; seul le chargement au focus reste visible.
 */
export function useAutoRefresh(
  load: (silent?: boolean) => void | Promise<void>,
  intervalMs = 30000,
) {
  useFocusEffect(
    useCallback(() => {
      load();
      const timer = setInterval(() => { load(true); }, intervalMs);
      const sub = AppState.addEventListener('change', (state) => {
        if (state === 'active') load(true);
      });
      return () => {
        clearInterval(timer);
        sub.remove();
      };
    }, [load, intervalMs]),
  );
}
