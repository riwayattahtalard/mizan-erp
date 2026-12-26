import React, { useEffect, useState } from 'react';
import { View, Text, TextInput, FlatList, TouchableOpacity, StyleSheet, ActivityIndicator, Alert, Platform, ToastAndroid } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { searchArticles, finalizeAppointment, updateAppointmentProducts } from '@mizan/core';
import { COLORS } from '@mizan/core';
import { centeredContent } from '@mizan/core';

interface Line { article: number | null; article_name: string; quantity: number }

export default function ProductsScreen({ route, navigation }: any) {
  const { appointmentId, clientName, initialProducts, editMode } = route.params || {};
  const insets = useSafeAreaInsets();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<{ id: number; name: string }[]>([]);
  const [lines, setLines] = useState<Line[]>(() =>
    (initialProducts || []).map((p: any) => ({
      article: p.article ?? null,
      article_name: p.article_name || '',
      quantity: Number(p.quantity) || 1,
    })),
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const h = setTimeout(async () => {
      try { setResults(await searchArticles(query)); } catch { setResults([]); }
    }, 300);
    return () => clearTimeout(h);
  }, [query]);

  // Petit toast de confirmation (Android uniquement — l'app est distribuée en APK).
  const toast = (msg: string) => {
    if (Platform.OS === 'android') ToastAndroid.show(msg, ToastAndroid.SHORT);
  };

  const addArticle = (a: { id: number; name: string }) => {
    setLines(prev => {
      const found = prev.find(l => l.article === a.id);
      if (found) return prev.map(l => l.article === a.id ? { ...l, quantity: l.quantity + 1 } : l);
      return [...prev, { article: a.id, article_name: a.name, quantity: 1 }];
    });
    // On termine la recherche : l'utilisateur voit le produit ajouté dans la
    // liste, ajuste la quantité, puis relance une recherche pour le suivant.
    setQuery('');
    setResults([]);
    toast(`${a.name} ajouté`);
  };

  const addFree = () => {
    if (!query.trim()) return;
    setLines(prev => [...prev, { article: null, article_name: query.trim(), quantity: 1 }]);
    setQuery('');
    setResults([]);
    toast(`${query.trim()} ajouté`);
  };

  const setQty = (idx: number, delta: number) =>
    setLines(prev => prev.map((l, i) => i === idx ? { ...l, quantity: Math.max(1, l.quantity + delta) } : l));

  // Saisie directe de la quantité utilisée (entiers ou décimaux).
  const setQtyValue = (idx: number, text: string) => {
    const cleaned = text.replace(',', '.').replace(/[^0-9.]/g, '');
    const n = cleaned === '' ? 0 : parseFloat(cleaned);
    setLines(prev => prev.map((l, i) => i === idx ? { ...l, quantity: isNaN(n) ? 0 : n } : l));
  };

  const removeLine = (idx: number) => setLines(prev => prev.filter((_, i) => i !== idx));

  // Un produit déjà sélectionné ne réapparaît pas dans les suggestions.
  const suggestions = results.filter(a => !lines.some(l => l.article === a.id));

  const validate = async () => {
    setSaving(true);
    try {
      // On n'envoie que les lignes avec une quantité valide (> 0).
      const payload = lines.filter(l => l.quantity > 0);
      if (editMode) {
        // Édition « produits uniquement » d'un passage déjà pointé/clôturé.
        await updateAppointmentProducts(appointmentId, payload);
        Alert.alert('Produits enregistrés', `Mise à jour des produits chez ${clientName || 'le client'}.`, [
          { text: 'OK', onPress: () => navigation.goBack() },
        ]);
      } else {
        await finalizeAppointment(appointmentId, payload);
        Alert.alert('Intervention clôturée', `Visite chez ${clientName || 'le client'} validée.`, [
          { text: 'OK', onPress: () => navigation.navigate('Main', { screen: 'Home' }) },
        ]);
      }
    } catch (e: any) {
      Alert.alert('Erreur', e?.response?.data?.detail || "Échec de l'enregistrement.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <View style={[styles.container, centeredContent]}>
      <Text style={styles.title}>{clientName}</Text>
      <Text style={styles.subtitle}>
        {editMode
          ? 'Ajoutez ou modifiez les produits utilisés pour ce passage.'
          : "Sélectionnez les produits utilisés pendant l'intervention."}
      </Text>

      <View style={styles.searchRow}>
        <TextInput
          style={styles.input}
          placeholder="Rechercher / saisir un produit…"
          value={query}
          onChangeText={setQuery}
          placeholderTextColor="#9ca3af"
        />
        <TouchableOpacity style={styles.addFree} onPress={addFree}><Text style={styles.addFreeText}>+ Libre</Text></TouchableOpacity>
      </View>

      {query.length > 0 && suggestions.length > 0 && (
        <View style={styles.suggestions}>
          {suggestions.slice(0, 6).map(a => (
            <TouchableOpacity key={a.id} style={styles.suggestion} onPress={() => addArticle(a)}>
              <Text style={styles.suggestionText}>{a.name}</Text>
              <Text style={styles.suggestionPlus}>+</Text>
            </TouchableOpacity>
          ))}
        </View>
      )}

      <Text style={styles.listTitle}>Produits sélectionnés ({lines.length})</Text>
      <FlatList
        data={lines}
        keyExtractor={(_, i) => String(i)}
        style={{ flex: 1 }}
        ListEmptyComponent={<Text style={styles.empty}>Aucun produit. Vous pouvez valider sans produit.</Text>}
        renderItem={({ item, index }) => (
          <View style={styles.line}>
            <Text style={styles.lineName}>{item.article_name}</Text>
            <View style={styles.qtyBox}>
              <TouchableOpacity onPress={() => setQty(index, -1)} style={styles.qtyBtn}><Text style={styles.qtyBtnText}>−</Text></TouchableOpacity>
              <TextInput
                style={styles.qtyInput}
                keyboardType="numeric"
                value={String(item.quantity)}
                onChangeText={(t) => setQtyValue(index, t)}
                selectTextOnFocus
              />
              <TouchableOpacity onPress={() => setQty(index, 1)} style={styles.qtyBtn}><Text style={styles.qtyBtnText}>+</Text></TouchableOpacity>
            </View>
            <TouchableOpacity onPress={() => removeLine(index)}><Text style={styles.remove}>✕</Text></TouchableOpacity>
          </View>
        )}
      />

      <TouchableOpacity style={[styles.validate, { marginBottom: insets.bottom + 8 }]} onPress={validate} disabled={saving}>
        {saving ? <ActivityIndicator color="#fff" /> : <Text style={styles.validateText}>{editMode ? 'Enregistrer les produits' : "Valider la fin de l'intervention"}</Text>}
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.white, padding: 16 },
  title: { fontSize: 20, fontWeight: '700', color: COLORS.text },
  subtitle: { fontSize: 14, color: COLORS.gray, marginBottom: 12 },
  searchRow: { flexDirection: 'row', gap: 8 },
  input: { flex: 1, borderWidth: 1, borderColor: COLORS.border, borderRadius: 10, padding: 12, fontSize: 15, color: COLORS.text },
  addFree: { paddingHorizontal: 14, justifyContent: 'center', backgroundColor: COLORS.lightGray, borderRadius: 10 },
  addFreeText: { color: COLORS.text, fontWeight: '600' },
  suggestions: { borderWidth: 1, borderColor: COLORS.border, borderRadius: 10, marginTop: 6 },
  suggestion: { flexDirection: 'row', justifyContent: 'space-between', padding: 12, borderBottomWidth: 1, borderBottomColor: COLORS.border },
  suggestionText: { fontSize: 15, color: COLORS.text, flex: 1 },
  suggestionPlus: { fontSize: 18, color: COLORS.primary, fontWeight: '700' },
  listTitle: { fontSize: 14, fontWeight: '700', color: COLORS.text, marginTop: 16, marginBottom: 8 },
  empty: { color: COLORS.gray, textAlign: 'center', marginTop: 20 },
  line: { flexDirection: 'row', alignItems: 'center', backgroundColor: COLORS.lightGray, borderRadius: 10, padding: 10, marginBottom: 8, gap: 10 },
  lineName: { flex: 1, fontSize: 15, color: COLORS.text },
  qtyBox: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  qtyBtn: { width: 32, height: 32, borderRadius: 8, backgroundColor: '#fff', alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: COLORS.border },
  qtyBtnText: { fontSize: 18, color: COLORS.primary },
  qtyInput: { fontSize: 16, fontWeight: '600', minWidth: 48, textAlign: 'center', borderWidth: 1, borderColor: COLORS.border, borderRadius: 8, paddingVertical: 4, paddingHorizontal: 6, backgroundColor: '#fff', color: COLORS.text },
  remove: { color: COLORS.red, fontSize: 16, paddingHorizontal: 6 },
  validate: { backgroundColor: COLORS.green, borderRadius: 12, padding: 16, alignItems: 'center', marginTop: 8 },
  validateText: { color: '#fff', fontSize: 16, fontWeight: '700' },
});
