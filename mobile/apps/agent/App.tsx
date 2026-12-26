import React from 'react';
import { ActivityIndicator, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { NavigationContainer } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import * as Notifications from 'expo-notifications';

import {
  AuthProvider,
  useAuth,
  navigationRef,
  navigate,
  OfflineBanner,
  UpdateChecker,
  COLORS,
  configureApp,
  fetchUnreadCount,
  chatSocket,
} from '@mizan/core';
import LoginScreen from './src/screens/LoginScreen';
import HomeScreen from './src/screens/HomeScreen';
import PlanningScreen from './src/screens/PlanningScreen';
import ScanScreen from './src/screens/ScanScreen';
import TimeClockScreen from './src/screens/TimeClockScreen';
import MyHrScreen from './src/screens/MyHrScreen';
import ProductsScreen from './src/screens/ProductsScreen';
import ManualPassageScreen from './src/screens/ManualPassageScreen';
import HistoryScreen from './src/screens/HistoryScreen';
import MessagesScreen from './src/screens/MessagesScreen';
import ChatScreen from './src/screens/ChatScreen';
import ProfileScreen from './src/screens/ProfileScreen';
import SettingsScreen from './src/screens/SettingsScreen';
import { callManager } from './src/call/callManager';
import CallOverlay, { CallEndToast } from './src/call/CallOverlay';

// Identité de l'app : pose l'en-tête X-App-ID (le backend vérifie que la
// société a souscrit à l'app Agent) et choisit le canal de mise à jour OTA.
configureApp('agent');

const Tab = createBottomTabNavigator();
const Stack = createNativeStackNavigator();

// Icônes Ionicons par onglet (variante pleine si actif, contour sinon).
const TAB_ICONS: Record<string, [keyof typeof Ionicons.glyphMap, keyof typeof Ionicons.glyphMap]> = {
  Home: ['home', 'home-outline'],
  Planning: ['calendar', 'calendar-outline'],
  Scan: ['qr-code', 'qr-code-outline'],
  TimeClock: ['finger-print', 'finger-print-outline'],
  MyHr: ['person', 'person-outline'],
  History: ['time', 'time-outline'],
  Messages: ['chatbubbles', 'chatbubbles-outline'],
};

function MainTabs() {
  // Badge de messages non lus sur l'onglet Messages (poll toutes les 60 s ;
  // l'écran Messages garde le compte exact en temps réel une fois ouvert).
  const [unread, setUnread] = React.useState(0);
  React.useEffect(() => {
    let alive = true;
    const refresh = () =>
      fetchUnreadCount().then((n) => { if (alive) setUnread(n); }).catch(() => undefined);
    refresh();
    const timer = setInterval(refresh, 60000);
    return () => { alive = false; clearInterval(timer); };
  }, []);

  return (
    <Tab.Navigator
      screenOptions={({ route }) => ({
        headerStyle: { backgroundColor: COLORS.primary },
        headerTintColor: '#fff',
        tabBarActiveTintColor: COLORS.primary,
        tabBarInactiveTintColor: COLORS.gray,
        tabBarIcon: ({ focused, color, size }) => {
          const [on, off] = TAB_ICONS[route.name] || ['ellipse', 'ellipse-outline'];
          return <Ionicons name={focused ? on : off} size={size} color={color} />;
        },
      })}
    >
      <Tab.Screen name="Home" component={HomeScreen} options={{ title: 'Accueil', tabBarLabel: 'Accueil' }} />
      <Tab.Screen name="Planning" component={PlanningScreen} options={{ title: 'Mon planning', tabBarLabel: 'Planning' }} />
      <Tab.Screen name="Scan" component={ScanScreen} options={{ title: 'Scanner un passage', tabBarLabel: 'Passage' }} />
      <Tab.Screen name="TimeClock" component={TimeClockScreen} options={{ title: 'Mon pointage', tabBarLabel: 'Pointage' }} />
      <Tab.Screen name="MyHr" component={MyHrScreen} options={{ title: 'Mon espace', tabBarLabel: 'Mon espace' }} />
      <Tab.Screen name="History" component={HistoryScreen} options={{ title: 'Historique', tabBarLabel: 'Historique' }} />
      <Tab.Screen
        name="Messages"
        component={MessagesScreen}
        options={{
          title: 'Messages',
          tabBarLabel: 'Messages',
          tabBarBadge: unread > 0 ? (unread > 99 ? '99+' : unread) : undefined,
        }}
      />
    </Tab.Navigator>
  );
}

function RootNavigator() {
  const { user, loading, companyId } = useAuth();

  // Ouvre la bonne conversation quand l'utilisateur tape une notification de
  // message (au premier plan, en arrière-plan, ou au démarrage à froid).
  // Connexion temps réel au niveau app : messages ET appels entrants, quel que
  // soit l'écran affiché (les écrans ne font que s'abonner).
  React.useEffect(() => {
    if (!user || companyId == null) return;
    chatSocket.connect(companyId);
    callManager.init();
    return () => chatSocket.disconnect();
  }, [user?.id, companyId]);

  React.useEffect(() => {
    if (!user) return;
    const handle = (response: Notifications.NotificationResponse | null) => {
      const data: any = response?.notification?.request?.content?.data || {};
      if (data.type === 'chat_message' && data.conversation_id) {
        const title = response?.notification?.request?.content?.title || 'Conversation';
        navigate('Chat', { conversationId: Number(data.conversation_id), title });
      } else if (data.type === 'call_invite' && data.conversation_id) {
        // Ouvre la conversation ; l'écran d'appel sonnera dès la reconnexion
        // WebSocket (le serveur rejoue l'invitation en attente).
        navigate('Chat', { conversationId: Number(data.conversation_id) });
      } else if (data.type === 'leave_request') {
        // Décision sur un congé : le salarié veut voir sa demande, pas
        // l'écran d'accueil. Passer par « Main » est nécessaire — l'onglet
        // vit dans le navigateur imbriqué, pas dans la pile racine.
        navigate('Main', { screen: 'MyHr' });
      }
    };
    const sub = Notifications.addNotificationResponseReceivedListener(handle);
    // Cas « app lancée depuis la notification » (démarrage à froid).
    Notifications.getLastNotificationResponseAsync().then((r) => { if (r) handle(r); });
    return () => sub.remove();
  }, [user]);

  if (loading) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center' }}>
        <ActivityIndicator size="large" color={COLORS.primary} />
      </View>
    );
  }

  return (
    <Stack.Navigator>
      {!user ? (
        <Stack.Screen name="Login" component={LoginScreen} options={{ headerShown: false }} />
      ) : (
        <>
          <Stack.Screen name="Main" component={MainTabs} options={{ headerShown: false }} />
          <Stack.Screen
            name="Products"
            component={ProductsScreen}
            options={{ title: 'Produits utilisés', headerStyle: { backgroundColor: COLORS.primary }, headerTintColor: '#fff' }}
          />
          <Stack.Screen
            name="ManualPassage"
            component={ManualPassageScreen}
            options={{ title: 'Validation manuelle', headerStyle: { backgroundColor: COLORS.primary }, headerTintColor: '#fff' }}
          />
          <Stack.Screen
            name="Chat"
            component={ChatScreen}
            options={({ route }: any) => ({
              title: route.params?.title || 'Conversation',
              headerStyle: { backgroundColor: COLORS.primary },
              headerTintColor: '#fff',
            })}
          />
          <Stack.Screen
            name="Profile"
            component={ProfileScreen}
            options={{ title: 'Mon profil', headerStyle: { backgroundColor: COLORS.primary }, headerTintColor: '#fff' }}
          />
          <Stack.Screen
            name="Settings"
            component={SettingsScreen}
            options={{ title: 'Réglages', headerStyle: { backgroundColor: COLORS.primary }, headerTintColor: '#fff' }}
          />
        </>
      )}
    </Stack.Navigator>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <AuthProvider>
        <StatusBar style="light" />
        <View style={{ flex: 1 }}>
          <OfflineBanner />
          <NavigationContainer ref={navigationRef}>
            <RootNavigator />
          </NavigationContainer>
          {/* Appels vocaux : l'overlay sonne quel que soit l'écran affiché. */}
          <CallOverlay />
          <CallEndToast />
          {/* Mise à jour de l'APK depuis le serveur Pi (hors Play Store). */}
          <UpdateChecker />
        </View>
      </AuthProvider>
    </SafeAreaProvider>
  );
}
