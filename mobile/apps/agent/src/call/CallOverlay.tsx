import React, { useEffect, useState } from 'react';
import { Modal, StyleSheet, Text, TouchableOpacity, Vibration, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { COLORS } from '@mizan/core';
import { callManager, CallInfo } from './callManager';

const END_LABELS: Record<string, string> = {
  rejected: 'Appel refusé',
  busy: 'Occupé',
  timeout: 'Pas de réponse',
  missed: 'Appel manqué',
  hangup: 'Appel terminé',
  connection_lost: 'Connexion perdue',
  mic_error: 'Micro inaccessible',
};

const formatElapsed = (startedAt: number) => {
  const total = Math.floor((Date.now() - startedAt) / 1000);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
};

export default function CallOverlay() {
  const [info, setInfo] = useState<CallInfo>(callManager.info);
  const [, setTick] = useState(0);

  useEffect(() => callManager.subscribe(setInfo), []);

  // Chronomètre pendant l'appel.
  useEffect(() => {
    if (info.status !== 'active') return;
    const timer = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [info.status]);

  // Vibration en boucle sur appel entrant.
  useEffect(() => {
    if (info.status === 'incoming') {
      Vibration.vibrate([500, 800], true);
      return () => Vibration.cancel();
    }
  }, [info.status]);

  if (info.status === 'idle') return null;

  return (
    <Modal visible transparent animationType="fade">
      <View style={styles.overlay}>
        <View style={styles.card}>
          <View style={styles.avatar}>
            <Ionicons name="call" size={30} color={COLORS.white} />
          </View>
          <Text style={styles.name} numberOfLines={1}>{info.peerName || 'Appel'}</Text>
          <Text style={styles.subtitle}>
            {info.status === 'incoming' && 'Appel entrant…'}
            {info.status === 'outgoing' && 'Appel en cours…'}
            {info.status === 'active' && info.startedAt && formatElapsed(info.startedAt)}
          </Text>

          <View style={styles.actions}>
            {info.status === 'incoming' && (
              <>
                <TouchableOpacity
                  style={[styles.roundBtn, styles.red]}
                  onPress={() => callManager.reject()}
                >
                  <Ionicons name="call" size={26} color={COLORS.white} style={styles.flipped} />
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.roundBtn, styles.green]}
                  onPress={() => callManager.accept()}
                >
                  <Ionicons name="call" size={26} color={COLORS.white} />
                </TouchableOpacity>
              </>
            )}

            {info.status === 'outgoing' && (
              <TouchableOpacity
                style={[styles.roundBtn, styles.red]}
                onPress={() => callManager.hangup('cancelled')}
              >
                <Ionicons name="call" size={26} color={COLORS.white} style={styles.flipped} />
              </TouchableOpacity>
            )}

            {info.status === 'active' && (
              <>
                <TouchableOpacity
                  style={[styles.roundBtn, info.muted ? styles.yellow : styles.gray]}
                  onPress={() => callManager.toggleMute()}
                >
                  <Ionicons name={info.muted ? 'mic-off' : 'mic'} size={24} color={COLORS.white} />
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.roundBtn, styles.red]}
                  onPress={() => callManager.hangup()}
                >
                  <Ionicons name="call" size={26} color={COLORS.white} style={styles.flipped} />
                </TouchableOpacity>
              </>
            )}
          </View>
        </View>
      </View>
    </Modal>
  );
}

/** Toast éphémère quand un appel se termine (affiché sans modal). */
export function CallEndToast() {
  const [reason, setReason] = useState<string | null>(null);

  useEffect(() => callManager.subscribe((info) => {
    setReason(info.status === 'idle' ? info.endReason : null);
  }), []);

  if (!reason) return null;
  return (
    <View style={styles.toast}>
      <Text style={styles.toastText}>{END_LABELS[reason] || 'Appel terminé'}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  overlay: {
    flex: 1, backgroundColor: 'rgba(17,24,39,0.92)',
    justifyContent: 'center', alignItems: 'center', padding: 24,
  },
  card: { alignItems: 'center', width: '100%' },
  avatar: {
    width: 84, height: 84, borderRadius: 42, backgroundColor: COLORS.primary,
    justifyContent: 'center', alignItems: 'center', marginBottom: 16,
  },
  name: { color: COLORS.white, fontSize: 22, fontWeight: '700', maxWidth: '90%' },
  subtitle: { color: 'rgba(255,255,255,0.7)', fontSize: 14, marginTop: 6 },
  actions: { flexDirection: 'row', gap: 40, marginTop: 48 },
  roundBtn: {
    width: 64, height: 64, borderRadius: 32,
    justifyContent: 'center', alignItems: 'center',
  },
  red: { backgroundColor: COLORS.red },
  green: { backgroundColor: COLORS.green },
  gray: { backgroundColor: '#4b5563' },
  yellow: { backgroundColor: '#d97706' },
  flipped: { transform: [{ rotate: '135deg' }] },
  toast: {
    position: 'absolute', bottom: 90, alignSelf: 'center',
    backgroundColor: 'rgba(17,24,39,0.95)', borderRadius: 10,
    paddingHorizontal: 16, paddingVertical: 8,
  },
  toastText: { color: COLORS.white, fontSize: 13 },
});
