import * as Location from "expo-location";
import { useState } from "react";
import { FlatList, Text, TextInput, View } from "react-native";
import { api, ApiError, newKey, type S } from "../api";
import { s } from "../theme";
import { Button, Card } from "../ui";

type Prof = S["ProfessionalPublic"];

export function FindScreen() {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Prof[]>([]);
  const [selected, setSelected] = useState<Prof | null>(null);
  const [slots, setSlots] = useState<S["SlotOut"][]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  async function search(useLocation: boolean) {
    setMsg(null);
    let coords: { lat: number; lng: number } | null = null;
    if (useLocation) {
      // One-time, coarse reading at the user's request. No background tracking.
      const perm = await Location.requestForegroundPermissionsAsync();
      if (perm.status === "granted") {
        const p = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
        coords = { lat: p.coords.latitude, lng: p.coords.longitude };
      } else setMsg("Location not allowed — searching without it.");
    }
    const params = new URLSearchParams({ q, ...(coords ? { lat: String(coords.lat), lng: String(coords.lng),
      radius_km: "50" } : {}) });
    try {
      setItems((await api<S["Page_ProfessionalPublic_"]>(`/discovery/professionals?${params}`)).items);
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "Could not reach HEALER."); }
  }

  async function open(p: Prof) {
    setSelected(p);
    setSlots(await api<S["SlotOut"][]>(`/professionals/${p.id}/availability?days=14`));
  }

  async function request(slot: S["SlotOut"]) {
    const me = await api<S["MeResponse"]>("/me");
    const type = slot.consultation_types.find((t) => t !== "home_visit");
    if (!me.patient_profile_id || !type || !selected) return;
    try {
      await api("/appointments", { headers: { "Idempotency-Key": newKey() }, body: {
        patient_id: me.patient_profile_id, slot_id: slot.id, consultation_type: type,
        confirm_fee: selected.fee_amount, acknowledged_request_not_confirmed: true } });
      const remote = type === "video" || type === "audio"
        ? " HEALER does not host calls: the professional shares a call link or calls you directly." : "";
      setMsg(`Request sent (${type.replace("_", " ")}). It is not confirmed until the professional accepts.${remote}`);
      setSelected(null);
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "Could not reach HEALER."); }
  }

  if (selected) {
    return (
      <View style={s.pad}>
        <Text style={s.h1}>{selected.display_name}</Text>
        <Text style={s.muted}>✓ Verified · {selected.category_label}</Text>
        <Text style={s.text}>This sends a request. It is confirmed only when the professional accepts.</Text>
        <FlatList data={slots} keyExtractor={(x) => x.id} ItemSeparatorComponent={() => <View style={{ height: 8 }} />}
          ListEmptyComponent={<Text style={s.muted}>No open times in the next two weeks.</Text>}
          renderItem={({ item }) => <Button secondary title={new Date(item.starts_at).toLocaleString("en-UG",
            { timeZone: "Africa/Kampala" })} onPress={() => request(item)} />} />
        <Button title="Back" secondary onPress={() => setSelected(null)} />
      </View>
    );
  }
  return (
    <View style={[s.pad, { flex: 1 }]}>
      <Text style={s.h1}>Find care</Text>
      <TextInput style={s.input} value={q} onChangeText={setQ} placeholder="Name, specialty or district"
        accessibilityLabel="Search" />
      <View style={{ flexDirection: "row", gap: 8 }}>
        <View style={{ flex: 1 }}><Button title="Search" onPress={() => search(false)} /></View>
        <View style={{ flex: 1 }}><Button title="Near me" secondary onPress={() => search(true)} /></View>
      </View>
      {msg && <Text style={s.muted} accessibilityRole="alert">{msg}</Text>}
      <FlatList data={items} keyExtractor={(p) => p.id} ItemSeparatorComponent={() => <View style={{ height: 8 }} />}
        renderItem={({ item }) => (
          <Card>
            <Text style={s.h3}>{item.display_name}</Text>
            <Text style={s.muted}>✓ Verified · {item.category_label}{item.distance_km != null ? ` · ${item.distance_km} km` : ""}</Text>
            <Text style={s.text}>{item.fee_amount != null ? `${item.fee_currency} ${item.fee_amount.toLocaleString()}` : "Fee not listed"}</Text>
            <Button title="View times" secondary onPress={() => open(item)} />
          </Card>
        )} />
    </View>
  );
}
