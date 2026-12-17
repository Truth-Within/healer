import { useCallback, useEffect, useState } from "react";
import { FlatList, RefreshControl, Text, View } from "react-native";
import { api, type S } from "../api";
import { s } from "../theme";
import { Card } from "../ui";

export function AppointmentsScreen() {
  const [items, setItems] = useState<S["AppointmentOut"][]>([]);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setItems((await api<S["Page_AppointmentOut_"]>("/appointments?scope=upcoming&limit=50")).items); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load().catch(() => undefined); }, [load]);
  return (
    <View style={[s.pad, { flex: 1 }]}>
      <Text style={s.h1}>Appointments</Text>
      <FlatList data={items} keyExtractor={(a) => a.id} refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        ItemSeparatorComponent={() => <View style={{ height: 8 }} />}
        ListEmptyComponent={<Text style={s.muted}>No upcoming appointments.</Text>}
        renderItem={({ item }) => (
          <Card>
            <Text style={s.h3}>{item.professional_name}</Text>
            <Text style={s.text}>{new Date(item.starts_at).toLocaleString("en-UG", { timeZone: "Africa/Kampala" })}</Text>
            <Text style={s.muted}>{item.status_label}</Text>
          </Card>
        )} />
    </View>
  );
}
