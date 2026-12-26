import React from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert,
  RefreshControl, TextInput,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { COLORS, apiErrorMessage, openDocument, centeredContent } from '@mizan/core';

import {
  getInvoices, validateInvoice, invoiceStatusLabel, invoicePdfUrl, Invoice,
} from '../api/billing';
import { ADMIN, formatAmount } from '../theme';

type FilterKey = 'all' | 'draft' | 'overdue';

const FILTERS: { key: FilterKey; label: string; params: Record<string, any> }[] = [
  { key: 'all', label: 'Toutes', params: {} },
  { key: 'draft', label: 'À valider', params: { status: 'draft' } },
  { key: 'overdue', label: 'En retard', params: { status: 'overdue' } },
];

const STATUS_TINT: Record<string, string> = {
  draft: COLORS.gray,
  open: COLORS.primary,
  sent: COLORS.primary,
  paid: COLORS.green,
  partially_paid: COLORS.orange,
  overdue: COLORS.red,
  cancelled: COLORS.gray,
};

export default function InvoicesScreen({ route }: any) {
  const [filter, setFilter] = React.useState<FilterKey>(route?.params?.filter ?? 'all');
  const [search, setSearch] = React.useState('');
  const [items, setItems] = React.useState<Invoice[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [refreshing, setRefreshing] = React.useState(false);
  const [error, setError] = React.useState('');
  const [validatingId, setValidatingId] = React.useState<number | null>(null);
  const [pdfId, setPdfId] = React.useState<number | null>(null);

  // Le tableau de bord ouvre cet écran avec un filtre déjà appliqué.
  React.useEffect(() => {
    if (route?.params?.filter) setFilter(route.params.filter);
  }, [route?.params?.filter]);

  const load = React.useCallback(async () => {
    const params = FILTERS.find((f) => f.key === filter)?.params ?? {};
    try {
      setItems(await getInvoices({ ...params, ...(search ? { search } : {}) }));
      setError('');
    } catch (e: any) {
      setError(apiErrorMessage(e, 'Impossible de charger les factures.'));
    } finally {
      setLoading(false);
    }
  }, [filter, search]);

  React.useEffect(() => {
    setLoading(true);
    // Petit délai pour ne pas requêter à chaque frappe dans la recherche.
    const timer = setTimeout(load, search ? 400 : 0);
    return () => clearTimeout(timer);
  }, [load, search]);

  const onRefresh = React.useCallback(async () => {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }, [load]);

  const openPdf = async (invoice: Invoice) => {
    setPdfId(invoice.id);
    try {
      await openDocument(
        invoicePdfUrl(invoice.id),
        `facture-${invoice.invoice_number || invoice.id}`,
      );
    } catch (e: any) {
      Alert.alert('PDF indisponible', apiErrorMessage(e, e?.message || 'Ouverture impossible.'));
    } finally {
      setPdfId(null);
    }
  };

  const confirmValidate = (invoice: Invoice) => {
    Alert.alert(
      'Valider la facture',
      `La facture ${invoice.invoice_number || '(brouillon)'} recevra son numéro légal `
      + `et sera verrouillée. Cette action est irréversible.`,
      [
        { text: 'Annuler', style: 'cancel' },
        {
          text: 'Valider',
          style: 'destructive',
          onPress: async () => {
            setValidatingId(invoice.id);
            try {
              const res = await validateInvoice(invoice.id);
              Alert.alert('Facture validée', `Numéro légal : ${res.invoice_number}`);
              await load();
            } catch (e: any) {
              Alert.alert('Validation impossible', apiErrorMessage(e, 'Échec de la validation.'));
            } finally {
              setValidatingId(null);
            }
          },
        },
      ],
    );
  };

  const renderItem = ({ item }: { item: Invoice }) => {
    const tint = STATUS_TINT[item.status] ?? COLORS.gray;
    return (
      <View style={styles.card}>
        <View style={styles.cardHead}>
          <Text style={styles.number}>{item.invoice_number || 'Brouillon'}</Text>
          <View style={[styles.badge, { backgroundColor: `${tint}1a` }]}>
            <Text style={[styles.badgeText, { color: tint }]}>
              {invoiceStatusLabel(item.status)}
            </Text>
          </View>
        </View>

        <Text style={styles.contact} numberOfLines={1}>{item.contact_name || '—'}</Text>
        <Text style={styles.dates}>
          Émise le {item.invoice_date}
          {item.due_date ? ` · échéance ${item.due_date}` : ''}
        </Text>

        <View style={styles.amounts}>
          <Text style={styles.total}>{formatAmount(item.total_amount)}</Text>
          {parseFloat(item.remaining_amount || '0') > 0 && (
            <Text style={styles.remaining}>
              Reste {formatAmount(item.remaining_amount)}
            </Text>
          )}
        </View>

        <View style={styles.actions}>
          <TouchableOpacity
            style={styles.secondaryBtn}
            onPress={() => openPdf(item)}
            disabled={pdfId === item.id}
          >
            {pdfId === item.id
              ? <ActivityIndicator size="small" color={ADMIN.primary} />
              : <Ionicons name="document-outline" size={16} color={ADMIN.primary} />}
            <Text style={styles.secondaryText}>PDF</Text>
          </TouchableOpacity>

          {item.status === 'draft' && (
            <TouchableOpacity
              style={styles.primaryBtn}
              onPress={() => confirmValidate(item)}
              disabled={validatingId === item.id}
            >
              {validatingId === item.id
                ? <ActivityIndicator color="#fff" size="small" />
                : (
                  <>
                    <Ionicons name="checkmark" size={16} color="#fff" />
                    <Text style={styles.primaryText}>Valider</Text>
                  </>
                )}
            </TouchableOpacity>
          )}
        </View>
      </View>
    );
  };

  return (
    <View style={styles.screen}>
      <View style={styles.searchBox}>
        <Ionicons name="search" size={18} color={COLORS.gray} />
        <TextInput
          style={styles.searchInput}
          placeholder="Rechercher un client, un numéro…"
          placeholderTextColor="#9ca3af"
          value={search}
          onChangeText={setSearch}
          autoCapitalize="none"
        />
      </View>

      <View style={styles.filters}>
        {FILTERS.map((f) => (
          <TouchableOpacity
            key={f.key}
            style={[styles.filter, filter === f.key && styles.filterOn]}
            onPress={() => setFilter(f.key)}
          >
            <Text style={[styles.filterText, filter === f.key && styles.filterTextOn]}>
              {f.label}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator size="large" color={ADMIN.primary} />
        </View>
      ) : (
        <FlatList
          data={items}
          keyExtractor={(i) => String(i.id)}
          renderItem={renderItem}
          contentContainerStyle={[styles.list, centeredContent]}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
          ListEmptyComponent={
            <Text style={styles.empty}>
              {error || 'Aucune facture pour ce filtre.'}
            </Text>
          }
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: COLORS.lightGray },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { padding: 16, paddingBottom: 32 },
  empty: { textAlign: 'center', color: COLORS.gray, marginTop: 32 },

  searchBox: {
    flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: COLORS.white,
    margin: 16, marginBottom: 8, paddingHorizontal: 12, borderRadius: 10,
    borderWidth: 1, borderColor: COLORS.border,
  },
  searchInput: { flex: 1, paddingVertical: 10, fontSize: 15, color: COLORS.text },

  filters: { flexDirection: 'row', gap: 8, paddingHorizontal: 16, paddingBottom: 8 },
  filter: {
    paddingVertical: 6, paddingHorizontal: 14, borderRadius: 999,
    backgroundColor: COLORS.white, borderWidth: 1, borderColor: COLORS.border,
  },
  filterOn: { backgroundColor: ADMIN.primary, borderColor: ADMIN.primary },
  filterText: { fontSize: 13, color: COLORS.text },
  filterTextOn: { color: '#fff', fontWeight: '600' },

  card: {
    backgroundColor: COLORS.white, borderRadius: 14, padding: 16, marginBottom: 12,
    borderWidth: 1, borderColor: COLORS.border,
  },
  cardHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  number: { fontSize: 15, fontWeight: '700', color: COLORS.text },
  badge: { paddingHorizontal: 8, paddingVertical: 3, borderRadius: 999 },
  badgeText: { fontSize: 11, fontWeight: '600' },
  contact: { fontSize: 14, color: COLORS.text, marginTop: 6 },
  dates: { fontSize: 12, color: COLORS.gray, marginTop: 2 },
  amounts: { flexDirection: 'row', alignItems: 'baseline', gap: 10, marginTop: 10 },
  total: { fontSize: 17, fontWeight: '700', color: COLORS.text },
  remaining: { fontSize: 12, color: COLORS.red },

  actions: { flexDirection: 'row', gap: 8, marginTop: 12 },
  secondaryBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 6, paddingVertical: 8,
    paddingHorizontal: 14, borderRadius: 8, borderWidth: 1, borderColor: COLORS.border,
  },
  secondaryText: { color: ADMIN.primary, fontWeight: '600', fontSize: 13 },
  primaryBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 6, paddingVertical: 8,
    paddingHorizontal: 16, borderRadius: 8, backgroundColor: COLORS.green,
  },
  primaryText: { color: '#fff', fontWeight: '600', fontSize: 13 },
});
