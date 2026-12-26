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
} from '@mizan/core';

import LoginScreen from './src/screens/LoginScreen';
import DashboardScreen from './src/screens/DashboardScreen';
import InvoicesScreen from './src/screens/InvoicesScreen';
import SupervisionScreen from './src/screens/SupervisionScreen';
import HrScreen from './src/screens/HrScreen';
import AccountScreen from './src/screens/AccountScreen';
import { ADMIN } from './src/theme';

// Identité de l'app : pose l'en-tête X-App-ID (le backend refuse la connexion
// si la société n'est pas abonnée à l'app Direction) et choisit le canal de
// mise à jour OTA (/app-releases/admin/).
configureApp('admin');

const Tab = createBottomTabNavigator();
const Stack = createNativeStackNavigator();

const TAB_ICONS: Record<string, [keyof typeof Ionicons.glyphMap, keyof typeof Ionicons.glyphMap]> = {
  Dashboard: ['stats-chart', 'stats-chart-outline'],
  Invoices: ['document-text', 'document-text-outline'],
  Supervision: ['people', 'people-outline'],
  Hr: ['briefcase', 'briefcase-outline'],
  Account: ['person-circle', 'person-circle-outline'],
};

function MainTabs() {
  return (
    <Tab.Navigator
      screenOptions={({ route }) => ({
        headerStyle: { backgroundColor: ADMIN.primary },
        headerTintColor: '#fff',
        tabBarActiveTintColor: ADMIN.primary,
        tabBarInactiveTintColor: COLORS.gray,
        tabBarIcon: ({ focused, color, size }) => {
          const [on, off] = TAB_ICONS[route.name] || ['ellipse', 'ellipse-outline'];
          return <Ionicons name={focused ? on : off} size={size} color={color} />;
        },
      })}
    >
      <Tab.Screen
        name="Dashboard"
        component={DashboardScreen}
        options={{ title: 'Tableau de bord', tabBarLabel: 'Pilotage' }}
      />
      <Tab.Screen
        name="Invoices"
        component={InvoicesScreen}
        options={{ title: 'Factures', tabBarLabel: 'Factures' }}
      />
      <Tab.Screen
        name="Supervision"
        component={SupervisionScreen}
        options={{ title: 'Équipes', tabBarLabel: 'Équipes' }}
      />
      <Tab.Screen
        name="Hr"
        component={HrScreen}
        options={{ title: 'Congés et présence', tabBarLabel: 'RH' }}
      />
      <Tab.Screen
        name="Account"
        component={AccountScreen}
        options={{ title: 'Mon compte', tabBarLabel: 'Compte' }}
      />
    </Tab.Navigator>
  );
}

function RootNavigator() {
  const { user, loading } = useAuth();

  // Une notification de congé doit ouvrir l'onglet RH. Sans ce handler, taper
  // « Demande de congé » ouvrait l'application sur le tableau de bord et
  // laissait le responsable chercher lui-même ce qu'on venait de lui signaler.
  React.useEffect(() => {
    if (!user) return;
    const handle = (response: Notifications.NotificationResponse | null) => {
      const data: any = response?.notification?.request?.content?.data || {};
      if (data.type === 'leave_request') {
        navigate('Main', { screen: 'Hr' });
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
        <ActivityIndicator size="large" color={ADMIN.primary} />
      </View>
    );
  }

  return (
    <Stack.Navigator>
      {!user ? (
        <Stack.Screen name="Login" component={LoginScreen} options={{ headerShown: false }} />
      ) : (
        <Stack.Screen name="Main" component={MainTabs} options={{ headerShown: false }} />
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
          <UpdateChecker />
        </View>
      </AuthProvider>
    </SafeAreaProvider>
  );
}
