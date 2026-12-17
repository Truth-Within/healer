import { StatusBar } from "expo-status-bar";
import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { logout, restoreSession } from "./api";
import { AppointmentsScreen } from "./screens/Appointments";
import { AssistantScreen } from "./screens/Assistant";
import { FindScreen } from "./screens/Find";
import { LoginScreen } from "./screens/Login";
import { s } from "./theme";
import { EmergencyBanner } from "./ui";

type Tab = "find" | "appointments" | "assistant";
const TABS: [Tab, string][] = [["find", "Find care"], ["appointments", "Appointments"], ["assistant", "Healer AI"]];

export default function App() {
  const [ready, setReady] = useState(false);
  const [signedIn, setSignedIn] = useState(false);
  const [tab, setTab] = useState<Tab>("find");

  useEffect(() => {
    restoreSession().then(setSignedIn).catch(() => setSignedIn(false)).finally(() => setReady(true));
  }, []);

  return (
    <SafeAreaProvider>
      <SafeAreaView style={s.screen}>
        <StatusBar style="dark" />
        <EmergencyBanner />
        {!ready ? <ActivityIndicator style={{ marginTop: 40 }} /> : !signedIn ? (
          <LoginScreen onSignedIn={() => setSignedIn(true)} />
        ) : (
          <>
            <View style={{ flex: 1 }}>
              {tab === "find" && <FindScreen />}
              {tab === "appointments" && <AppointmentsScreen />}
              {tab === "assistant" && <AssistantScreen />}
            </View>
            <View style={s.tabs} accessibilityRole="tablist">
              {TABS.map(([key, label]) => (
                <Pressable key={key} style={s.tab} accessibilityRole="tab" accessibilityState={{ selected: tab === key }}
                  onPress={() => setTab(key)}>
                  <Text style={{ fontWeight: tab === key ? "700" : "400" }}>{label}</Text>
                </Pressable>
              ))}
              <Pressable style={s.tab} accessibilityRole="button" onPress={async () => { await logout(); setSignedIn(false); }}>
                <Text>Sign out</Text>
              </Pressable>
            </View>
          </>
        )}
      </SafeAreaView>
    </SafeAreaProvider>
  );
}
