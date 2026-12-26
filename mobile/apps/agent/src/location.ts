// Relevé de position « best-effort » pour le pointage (piste B).
// Ne bloque jamais le scan : en cas de refus, d'indisponibilité ou de timeout,
// renvoie null et le pointage se fait sans coordonnées.
import * as Location from 'expo-location';

export type Coords = { latitude: number; longitude: number };

let permissionAsked = false;

export async function getCurrentCoords(timeoutMs = 6000): Promise<Coords | null> {
  try {
    let { status } = await Location.getForegroundPermissionsAsync();
    if (status !== 'granted' && !permissionAsked) {
      permissionAsked = true;
      status = (await Location.requestForegroundPermissionsAsync()).status;
    }
    if (status !== 'granted') return null;

    const pos = await Promise.race([
      Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced }),
      new Promise<null>((resolve) => setTimeout(() => resolve(null), timeoutMs)),
    ]);
    if (!pos) return null;
    const { latitude, longitude } = pos.coords;
    if (!latitude || !longitude) return null;
    return { latitude, longitude };
  } catch {
    return null;
  }
}
