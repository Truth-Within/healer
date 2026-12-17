import { useState } from "react";
import { Text, TextInput, View } from "react-native";
import { ApiError, login } from "../api";
import { s } from "../theme";
import { Button } from "../ui";

export function LoginScreen({ onSignedIn }: { onSignedIn(): void }) {
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <View style={s.pad}>
      <Text style={s.h1}>HEALER</Text>
      <Text style={s.muted}>Care should be closer.</Text>
      <Text accessibilityRole="text" style={s.text}>Email or phone</Text>
      <TextInput style={s.input} value={identifier} onChangeText={setIdentifier} autoCapitalize="none"
        autoComplete="username" accessibilityLabel="Email or phone" />
      <Text style={s.text}>Password</Text>
      <TextInput style={s.input} value={password} onChangeText={setPassword} secureTextEntry autoComplete="password"
        accessibilityLabel="Password" />
      {error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      <Button title={busy ? "Signing in…" : "Sign in"} disabled={busy} onPress={async () => {
        setBusy(true); setError(null);
        try { await login(identifier, password); onSignedIn(); }
        catch (e) { setError(e instanceof ApiError ? e.message : "Could not reach HEALER."); }
        finally { setBusy(false); }
      }} />
    </View>
  );
}
