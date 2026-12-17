import type { ReactNode } from "react";
import { Pressable, Text, View } from "react-native";
import { s } from "./theme";

export function Button({ title, onPress, secondary, disabled }: {
  title: string; onPress(): void; secondary?: boolean; disabled?: boolean;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
      style={[s.btn, secondary && s.btnSecondary, disabled && { opacity: 0.5 }]}>
      <Text style={[s.btnText, secondary && s.btnSecondaryText]}>{title}</Text>
    </Pressable>
  );
}

export function Card({ children }: { children: ReactNode }) {
  return <View style={s.card}>{children}</View>;
}

export function EmergencyBanner() {
  return (
    <View style={s.emergency} accessibilityRole="alert">
      <Text style={s.emergencyText}>Emergency? Call 112 or go to the nearest emergency department. HEALER does not
        dispatch ambulances.</Text>
    </View>
  );
}
