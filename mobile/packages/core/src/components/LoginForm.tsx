// Formulaire de connexion commun aux deux applications.
//
// Chaque app garde son écran (titre, accroche, couleur d'accent) ; la logique
// est ici, pour qu'un correctif — comme l'affichage du refus d'abonnement —
// ne s'applique plus à une seule des deux.
import React, { useEffect, useState } from 'react';
import {
  Text, TextInput, TouchableOpacity, StyleSheet, ActivityIndicator,
  KeyboardAvoidingView, Platform, Image, ImageSourcePropType,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import AsyncStorage from '@react-native-async-storage/async-storage';

import { useAuth } from '../auth/AuthContext';
import { apiErrorMessage } from '../api/errors';
import { COLORS } from '../config';

interface Props {
  logo: ImageSourcePropType;
  title: string;
  subtitle: string;
  brandColor: string;
  buttonColor: string;
}

export default function LoginForm({ logo, title, subtitle, brandColor, buttonColor }: Props) {
  const { login } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  // Pré-remplit le dernier email utilisé (clé partagée entre les deux apps : sur
  // un téléphone qui a les deux, on ne resaisit pas son email deux fois).
  useEffect(() => {
    AsyncStorage.getItem('mizan.lastEmail').then((v) => { if (v) setEmail(v); });
  }, []);

  const onSubmit = async () => {
    if (!email || !password) { setError('Email et mot de passe requis.'); return; }
    setLoading(true);
    setError('');
    try {
      await login(email.trim(), password);
    } catch (e: any) {
      // Couvre aussi le refus d'abonnement (« votre société n'est pas abonnée
      // à cette application »), renvoyé par le backend en non_field_errors.
      setError(apiErrorMessage(e, 'Identifiants incorrects.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={styles.container}
      >
        <Image source={logo} style={styles.mark} resizeMode="contain" />
        <Text style={[styles.brand, { color: brandColor }]}>Mizan</Text>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.subtitle}>{subtitle}</Text>

        {!!error && <Text style={styles.error}>{error}</Text>}

        <TextInput
          style={styles.input}
          placeholder="Email"
          autoCapitalize="none"
          keyboardType="email-address"
          value={email}
          onChangeText={setEmail}
          placeholderTextColor="#9ca3af"
        />
        <TextInput
          style={styles.input}
          placeholder="Mot de passe"
          secureTextEntry
          value={password}
          onChangeText={setPassword}
          placeholderTextColor="#9ca3af"
          onSubmitEditing={onSubmit}
        />

        <TouchableOpacity
          style={[styles.button, { backgroundColor: buttonColor }]}
          onPress={onSubmit}
          disabled={loading}
        >
          {loading
            ? <ActivityIndicator color="#fff" />
            : <Text style={styles.buttonText}>Se connecter</Text>}
        </TouchableOpacity>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: COLORS.white },
  container: { flex: 1, justifyContent: 'center', padding: 24 },
  mark: { alignSelf: 'center', width: 76, height: 76, marginBottom: 12 },
  brand: { fontSize: 28, fontWeight: '800', textAlign: 'center', letterSpacing: -0.5 },
  title: { fontSize: 19, fontWeight: '600', textAlign: 'center', color: COLORS.text, marginTop: 6 },
  subtitle: { fontSize: 14, color: COLORS.gray, textAlign: 'center', marginBottom: 24 },
  error: { color: COLORS.red, textAlign: 'center', marginBottom: 12 },
  input: {
    borderWidth: 1, borderColor: COLORS.border, borderRadius: 10, padding: 14,
    marginBottom: 12, fontSize: 16, color: COLORS.text,
  },
  button: { borderRadius: 10, padding: 16, alignItems: 'center', marginTop: 8 },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
});
