import { StyleSheet } from "react-native";

export const colors = { teal900: "#0b3b3c", teal700: "#0f5e5f", mint100: "#e6f5ef", ink: "#142022", muted: "#4c5d60",
  line: "#d5e0de", bg: "#f7faf9", danger: "#a31d1d", dangerBg: "#fdecec", warnBg: "#fff6df" };

export const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  pad: { padding: 16, gap: 12 },
  h1: { fontSize: 24, fontWeight: "700", color: colors.teal900 },
  h3: { fontSize: 17, fontWeight: "600", color: colors.ink },
  text: { fontSize: 16, color: colors.ink, lineHeight: 23 },
  muted: { fontSize: 14, color: colors.muted },
  card: { backgroundColor: "#fff", borderColor: colors.line, borderWidth: 1, borderRadius: 12, padding: 14, gap: 6 },
  input: { minHeight: 48, borderWidth: 1, borderColor: "#9fb3b1", borderRadius: 10, paddingHorizontal: 12, fontSize: 16,
    backgroundColor: "#fff" },
  btn: { minHeight: 48, borderRadius: 10, backgroundColor: colors.teal700, alignItems: "center", justifyContent: "center",
    paddingHorizontal: 16 },
  btnText: { color: "#fff", fontSize: 16, fontWeight: "600" },
  btnSecondary: { backgroundColor: "#fff", borderWidth: 1, borderColor: colors.teal700 },
  btnSecondaryText: { color: colors.teal700 },
  emergency: { backgroundColor: colors.dangerBg, padding: 8 },
  emergencyText: { color: colors.danger, fontSize: 14 },
  tabs: { flexDirection: "row", borderTopWidth: 1, borderColor: colors.line, backgroundColor: "#fff" },
  tab: { flex: 1, minHeight: 56, alignItems: "center", justifyContent: "center" },
  error: { color: colors.danger },
});
