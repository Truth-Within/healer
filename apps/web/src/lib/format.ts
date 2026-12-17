const TZ = "Africa/Kampala";

export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-UG", {
    weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: TZ,
  }).format(new Date(iso));
}

export function money(amount: number | null | undefined, currency = "UGX"): string {
  if (amount === null || amount === undefined) return "Fee not listed";
  return `${currency} ${amount.toLocaleString("en-UG")}`;
}

export function label(value: string): string {
  return value.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function km(value: number | null | undefined): string | null {
  return value === null || value === undefined ? null : `${value.toFixed(1)} km`;
}

/** HEALER does not host calls. Shown wherever a remote consultation type is chosen or displayed. */
export const REMOTE_CALL_NOTE =
  "HEALER does not host video or phone calls. The professional shares a call link or calls you directly.";

export function isRemote(consultationType: string | null | undefined): boolean {
  return consultationType === "video" || consultationType === "audio";
}
