export const rupees = (value: number | null | undefined): string => {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
};

export const rupeesExact = (value: number | null | undefined): string => {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `₹${value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

export const spiceLabel = (level: number): string => {
  if (level <= 0) return "No heat";
  if (level === 1) return "Mild";
  if (level === 2) return "Light";
  if (level === 3) return "Medium";
  if (level === 4) return "Spicy";
  return "Very spicy";
};

export const dietLabel = (diet: string): string => {
  switch (diet) {
    case "veg":
      return "Vegetarian";
    case "nonveg":
      return "Non-vegetarian";
    case "jain":
      return "Jain";
    case "eggetarian":
      return "Eggetarian";
    default:
      return diet;
  }
};

export const priceBand = (band: number): string => "₹".repeat(Math.max(1, Math.min(4, band)));

export const minutes = (value: number): string => `${Math.round(value)} min`;

export const clockTime = (iso: string): string => {
  try {
    return new Date(iso).toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
  } catch {
    return "";
  }
};

export const relativeTime = (iso: string): string => {
  try {
    const then = new Date(iso).getTime();
    const diff = Date.now() - then;
    if (diff < 60_000) return "just now";
    if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} min ago`;
    if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} h ago`;
    return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  } catch {
    return "";
  }
};

/** Cuisine → tile colours, so every dish tile is deterministic and consistent. */
export const cuisineTile = (cuisine?: string): { a: string; b: string } => {
  const key = (cuisine || "").toLowerCase();
  if (key.includes("biryani")) return { a: "#4a2f14", b: "#141018" };
  if (key.includes("south")) return { a: "#14402c", b: "#0f1512" };
  if (key.includes("north")) return { a: "#472a1b", b: "#16100f" };
  if (key.includes("chinese")) return { a: "#40202c", b: "#150f14" };
  if (key.includes("sea")) return { a: "#123544", b: "#0d1319" };
  if (key.includes("dessert")) return { a: "#43243a", b: "#150f16" };
  if (key.includes("healthy")) return { a: "#20401f", b: "#0f150f" };
  if (key.includes("street")) return { a: "#46371a", b: "#151207" };
  return { a: "#2c2a3c", b: "#101018" };
};

export const orderStatusLabel = (status: string): string =>
  ({
    PLACED: "Placed",
    ACCEPTED: "Accepted",
    PREPARING: "Preparing",
    OUT_FOR_DELIVERY: "Out for delivery",
    DELIVERED: "Delivered",
    CANCELLED: "Cancelled",
  }[status] || status);

export const statusTone = (status: string): "amber" | "mint" | "coral" | "neutral" => {
  if (status === "DELIVERED") return "mint";
  if (status === "CANCELLED") return "coral";
  if (status === "OUT_FOR_DELIVERY") return "amber";
  return "neutral";
};

/**
 * Minimal markdown → React-safe HTML for chat replies.
 * Only bold, italics, inline code, bullet lists and links are supported, which
 * is exactly what the Genie produces.
 */
export function renderMarkdown(text: string): string {
  const escape = (s: string) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  const lines = text.split("\n");
  const out: string[] = [];
  let inList = false;

  const inline = (line: string) =>
    escape(line)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
      // underscore italics — guarded so snake_case identifiers survive
      .replace(/(^|[^_\w])_([^_\n]+)_(?=[^_\w]|$)/g, "$1<em>$2</em>")
      .replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
      );

  for (const raw of lines) {
    const line = raw.trimEnd();
    if (/^\s*[-•]\s+/.test(line)) {
      if (!inList) {
        out.push("<ul>");
        inList = true;
      }
      out.push(`<li>${inline(line.replace(/^\s*[-•]\s+/, ""))}</li>`);
      continue;
    }
    if (inList) {
      out.push("</ul>");
      inList = false;
    }
    if (line.trim() === "") {
      out.push("");
    } else {
      out.push(`<p>${inline(line)}</p>`);
    }
  }
  if (inList) out.push("</ul>");
  return out.join("\n");
}
