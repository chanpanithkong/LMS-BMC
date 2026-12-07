import km from "@/lib/locales/km.json";

export type Lang = "en" | "km";

const KM = km as Record<string, string>;
let current: Lang = "en";

export function setCurrentLang(l: Lang) {
  current = l;
  if (typeof document !== "undefined") {
    document.documentElement.lang = l;
  }
}

export function getCurrentLang(): Lang {
  return current;
}

export function translate(
  text: string,
  lang: Lang = current,
  vars?: Record<string, string | number | null | undefined>
): string {
  let out = text;
  if (lang === "km") {
    const normalized = text.trim().toUpperCase().replace(/\s+/g, "_");
    out = KM[text] ?? KM[text.trim()] ?? KM[normalized] ?? translatePattern(text.trim()) ?? text;
  }
  if (vars) {
    out = out.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m) + "");
  }
  return out;
}

// Server texts that carry numbers (report notes, totals): the Khmer entry is a template with {0}, {1}, ...
// Each captured value is itself translated when it is a known word or a "Label 1,234.00" list.
const PATTERNS: [RegExp, string][] = [
  [/^(\d+) (loans|confirmed|modifications|receipts|installments|promises|contacts|journals|items)$/, "{0} {1}"],
  [/^Loan (\S+) \((\w+)\)\. Opening balance owed ([\d.,-]+); closing ([\d.,-]+)\.$/, "Loan {0} ({1}). Opening balance owed {2}; closing {3}."],
  [/^Loan (\S+), schedule version (\d+)\.$/, "Loan {0}, schedule version {1}."],
  [/^By method: (.*)$/, "By method: {0}"],
  [/^By source: (.*)$/, "By source: {0}"],
  [/^By category: (.*)$/, "By category: {0}"],
  [/^Kept (\d+), broken (\d+), pending (\d+), cancelled (\d+); kept rate ([\d.]+) % of decided promises\.$/,
    "Kept {0}, broken {1}, pending {2}, cancelled {3}; kept rate {4} % of decided promises."],
  [/^Share of each starting bucket's principal by bucket on ([\d/]+)\. New loans are not included\.$/,
    "Share of each starting bucket's principal by bucket on {0}. New loans are not included."],
  [/^(Balanced|NOT balanced) · (\d+) loans · cache differences: (\d+)$/, "{0} · {1} loans · cache differences: {2}"],
  [/^Missing account mappings: (.*)$/, "Missing account mappings: {0}"],
  [/^(\w+) provider is not configured$/, "{0} provider is not configured"],
  [/^Policy version (\d+) in force from ([\d-]+); base: (.+)\.$/, "Policy version {0} in force from {1}; base: {2}."],
  [/^(.+) \((\d+)(\+|-\d+) days, ([\d.]+) %\): (\d+) loans, base ([\d.,-]+), provision ([\d.,-]+)$/,
    "{0} ({1}{2} days, {3} %): {4} loans, base {5}, provision {6}"],
  [/^Reporting date minus the due date of the oldest installment with unpaid principal and interest above the tolerance \((.+)\)$/,
    "Reporting date minus the due date of the oldest installment with unpaid principal and interest above the tolerance ({0})"],
];

function sentenceCase(s: string): string {
  const t = s.replace(/_/g, " ").toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function translatePart(part: string): string {
  if (/^[\d.,\s%+/-]*$/.test(part)) return part;
  const direct = KM[part] ?? KM[sentenceCase(part)];
  if (direct) return direct;
  if (part.includes(", ")) return part.split(", ").map(translatePart).join(", ");
  const m = part.match(/^(.*?) ([\d.,-]+)$/);
  if (m) return `${translatePart(m[1])} ${m[2]}`;
  return part;
}

function translatePattern(text: string): string | undefined {
  for (const [re, key] of PATTERNS) {
    const m = text.match(re);
    if (!m) continue;
    const tpl = KM[key];
    if (!tpl) return undefined;
    // "{1}" of the count pattern is a unit word: translate it with its own entry.
    return tpl.replace(/\{(\d+)\}/g, (_, i) => translatePart(m[Number(i) + 1] ?? ""));
  }
  return undefined;
}

export function tStatus(status: string, lang: Lang = current): string {
  const key = status.toUpperCase();
  if (lang === "km" && KM[key]) {
    return KM[key];
  }
  return status.replaceAll("_", " ");
}

export const DICTIONARY = {
  en: {
    appTitle: "LMS",
    appSubtitle: "Loan Management System",
    searchPlaceholder: "Search or jump to a page (Ctrl+K)...",
    quickCreate: "Quick Create",
    logout: "Sign Out",
    nav: { dashboard: "Dashboard" },
    common: {
      add: "Add New",
      save: "Save",
      cancel: "Cancel",
      search: "Search...",
      loading: "Loading data...",
      empty: "No records found",
      actions: "Actions",
      status: "Status",
      exportPdf: "Export PDF",
      exportExcel: "Export Excel (.xlsx)",
      totalUsd: "Total (USD)",
      totalKhr: "Total (KHR)",
    },
  },
  km: {
    appTitle: "LMS",
    appSubtitle: "ប្រព័ន្ធគ្រប់គ្រងប្រាក់កម្ចី",
    searchPlaceholder: "ស្វែងរក ឬលោតទៅទំព័រ (Ctrl+K)...",
    quickCreate: "បង្កើតថ្មី",
    logout: "ចាកចេញ",
    nav: { dashboard: "ផ្ទាំងគ្រប់គ្រង" },
    common: {
      add: "បន្ថែមថ្មី",
      save: "រក្សាទុក",
      cancel: "បោះបង់",
      search: "ស្វែងរក...",
      loading: "កំពុងផ្ទុកទិន្នន័យ...",
      empty: "មិនមានទិន្នន័យ",
      actions: "សកម្មភាព",
      status: "ស្ថានភាព",
      exportPdf: "ទាញយក PDF",
      exportExcel: "ទាញយក Excel (.xlsx)",
      totalUsd: "សរុប (ដុល្លារ)",
      totalKhr: "សរុប (រៀល)",
    },
  },
} as const;
