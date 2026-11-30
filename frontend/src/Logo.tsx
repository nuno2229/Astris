import { useEffect, useState } from "react";
import { Account, api, Tx } from "./api";

/** Merchant + account pictures (v0.2.0). Order: your own picture -> the shop's real logo (only when a household
 *  owner turned on merchant logos) -> a built-in badge in the shop's colour -> a category emoji / initials. */

let logosOn: Promise<boolean> | null = null;
const failed = new Set<string>();
export function merchantLogosEnabled(): Promise<boolean> {
  logosOn ??= api.get<{ enabled: boolean }>("/api/merchant-logos").then((r) => r.enabled).catch(() => false);
  return logosOn;
}
export function resetMerchantLogos() { logosOn = null; failed.clear(); }

const CATEGORY_ICON: Record<string, string> = {
  Groceries: "🛒", "Eating out": "🍽️", Transport: "🚆", Bills: "💡", Housing: "🏠", Shopping: "🛍️", Entertainment: "🎬",
  Subscriptions: "🔁", Health: "💊", "Personal care": "💇", Travel: "✈️", Kids: "🧸", Pets: "🐾", "Gifts & donations": "🎁",
  Cash: "💵", Transfers: "↔️", Income: "💰", "Fees & charges": "🧾", Other: "•",
};

function initials(name: string): string {
  const w = name.replace(/[^\p{L}\p{N}& ]/gu, " ").trim().split(/\s+/).filter(Boolean);
  return ((w[0]?.[0] ?? "?") + (w.length > 1 ? w[1][0] : "")).toUpperCase();
}

/** Readable text on a brand colour. */
function inkOn(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  return 0.299 * r + 0.587 * g + 0.114 * b > 160 ? "#111" : "#fff";
}

export function MerchantLogo({ tx, size = 40 }: { tx: Tx; size?: number }) {
  const [on, setOn] = useState(false);
  const [broken, setBroken] = useState<string | null>(null);
  useEffect(() => { if (tx.brand) merchantLogosEnabled().then(setOn); }, [tx.brand]);
  const name = tx.merchant ?? tx.description;
  const own = tx.payee_logo && tx.merchant_key ? `/api/payees/${encodeURIComponent(tx.merchant_key)}/logo` : null;
  const real = on && tx.brand && !failed.has(tx.brand) ? `/api/merchant-logos/${tx.brand}` : null;
  const src = [own, real].find((u) => u && u !== broken) ?? null;
  const style = { width: size, height: size, fontSize: size * 0.38 };
  if (src) {
    return <img className="logo" src={src} alt="" style={style} loading="lazy"
      onError={() => { if (src === real && tx.brand) failed.add(tx.brand); setBroken(src); }} />;
  }
  if (tx.brand_color) {
    return <span className="logo badge" aria-hidden="true" style={{ ...style, background: tx.brand_color, color: inkOn(tx.brand_color) }}>{initials(name)}</span>;
  }
  const emoji = tx.category ? CATEGORY_ICON[tx.category] : null;
  return <span className="logo plain" aria-hidden="true" style={style}>{emoji && emoji !== "•" ? emoji : initials(name)}</span>;
}

const TYPE_ICON: Record<Account["type"], string> = { bank: "🏦", card: "💳", cash: "👛", savings: "🐖", loan: "📄", mortgage: "🏠", investment: "📈" };

/** Account picture: your upload -> your icon -> the bank's real logo (if shop logos are on) -> bank badge -> type icon. */
export function AccountLogo({ a, size = 40 }: { a: Pick<Account, "id" | "name" | "type" | "icon" | "logo_at" | "brand" | "brand_color" | "institution">; size?: number }) {
  const [broken, setBroken] = useState<string | null>(null);
  const [on, setOn] = useState(false);
  useEffect(() => { if (a.brand) merchantLogosEnabled().then(setOn); }, [a.brand]);
  const style = { width: size, height: size, fontSize: size * 0.5 };
  const own = a.logo_at ? `/api/accounts/${a.id}/logo?v=${encodeURIComponent(a.logo_at)}` : null;
  const real = !a.icon && on && a.brand && !failed.has(a.brand) ? `/api/merchant-logos/${a.brand}` : null;
  const src = [own, real].find((u) => u && u !== broken) ?? null;
  if (src) {
    return <img className="logo" src={src} alt="" style={style}
      onError={() => { if (src === real && a.brand) failed.add(a.brand); setBroken(src); }} />;
  }
  if (!a.icon && a.brand_color) {
    return <span className="logo badge" aria-hidden="true" style={{ ...style, fontSize: size * 0.38, background: a.brand_color, color: inkOn(a.brand_color) }}>
      {initials(a.institution ?? a.name)}</span>;
  }
  return <span className="logo plain" aria-hidden="true" style={style}>{a.icon || TYPE_ICON[a.type]}</span>;
}

export const ACCOUNT_ICONS = ["🏦", "💳", "👛", "🐖", "💷", "💶", "💵", "🏠", "🚗", "✈️", "🎓", "🧾", "💼", "🎁", "🛒", "⭐", "❤️", "🌙"];
