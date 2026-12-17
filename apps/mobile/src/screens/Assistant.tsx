import { useEffect, useState } from "react";
import { FlatList, Text, TextInput, View } from "react-native";
import { api, ApiError, type S } from "../api";
import { colors, s } from "../theme";
import { Button } from "../ui";

type Msg = S["AIMessageOut"];
interface Card { type: string; action_id?: string; summary?: string }

export function AssistantScreen() {
  const [conv, setConv] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [decided, setDecided] = useState<Record<string, string>>({});

  useEffect(() => {
    api<S["ConversationOut"]>("/ai/conversations", { body: {} }).then((c) => setConv(c.id)).catch(() => undefined);
  }, []);

  async function send() {
    if (!conv || !text.trim()) return;
    setBusy(true);
    try {
      const out = await api<Msg[]>(`/ai/conversations/${conv}/messages`, { body: { text } });
      setMsgs((m) => [...m, ...out]);
      setText("");
    } finally { setBusy(false); }
  }

  async function decide(id: string, ok: boolean) {
    try {
      const r = await api<S["ActionOut"]>(`/ai/actions/${id}/${ok ? "confirm" : "reject"}`, { method: "POST" });
      setDecided((d) => ({ ...d, [id]: r.notice ?? (ok ? "Done." : "Nothing was sent.") }));
    } catch (e) { setDecided((d) => ({ ...d, [id]: e instanceof ApiError ? e.message : "Failed." })); }
  }

  return (
    <View style={[s.pad, { flex: 1 }]}>
      <Text style={s.h1}>Healer AI</Text>
      <Text style={s.muted}>Not a doctor. Nothing is booked until you press Confirm.</Text>
      <FlatList data={msgs} keyExtractor={(m) => m.id} renderItem={({ item }) => {
        const cards = ((item.attachments as { cards?: Card[] }).cards ?? []).filter((c) => c.type === "pending_action");
        return (
          <View style={{ alignSelf: item.role === "user" ? "flex-end" : "flex-start", maxWidth: "88%", marginBottom: 8,
            backgroundColor: item.role === "user" ? colors.teal700 : "#fff", borderRadius: 14, padding: 10,
            borderWidth: item.role === "user" ? 0 : 1, borderColor: colors.line }}>
            <Text style={{ color: item.role === "user" ? "#fff" : colors.ink, fontSize: 16 }}>{item.content}</Text>
            {cards.map((c) => (
              <View key={c.action_id} style={{ marginTop: 8, gap: 6, backgroundColor: colors.warnBg, padding: 8, borderRadius: 8 }}>
                <Text>{c.summary}</Text>
                {decided[c.action_id!] ? <Text>{decided[c.action_id!]}</Text> : (
                  <View style={{ flexDirection: "row", gap: 8 }}>
                    <View style={{ flex: 1 }}><Button title="Confirm" onPress={() => decide(c.action_id!, true)} /></View>
                    <View style={{ flex: 1 }}><Button title="Cancel" secondary onPress={() => decide(c.action_id!, false)} /></View>
                  </View>
                )}
              </View>
            ))}
          </View>
        );
      }} />
      <TextInput style={s.input} value={text} onChangeText={setText} placeholder="Ask about finding care…"
        accessibilityLabel="Message" maxLength={2000} />
      <Button title={busy ? "Sending…" : "Send"} disabled={busy || !conv} onPress={send} />
    </View>
  );
}
