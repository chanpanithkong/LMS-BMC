// Navigation config — the ONLY file to edit when adding modules to the sidebar.
// Generated/maintained from the SRS "Screen Inventory and Application Sitemap" (Section 14.3)
// and "Navigation group" table. Labels are English source strings; Khmer comes from
// lib/locales/km.json via tr(). `module` must match a key in backend app/core/rbac.py MODULES.
import type { LucideIcon } from "lucide-react";
import { LayoutDashboard, Users, ShieldCheck, Bell, Settings, ScrollText, UserRound, FileText, Package, Calculator, Building, ClipboardList, Gavel, Landmark, Shield, FileStack, HandCoins, Coins, Vault, BookOpen, Siren, BarChart3, Mail, Rocket, Gem, FileX2, Webhook, Smartphone, Scale, Banknote, KeyRound, Percent } from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  module: string;
}

export interface NavGroup {
  key: string;
  label: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    key: "main",
    label: "Main",
    items: [{ href: "/", label: "Dashboard", icon: LayoutDashboard, module: "dashboard" }],
  },
  {
    key: "customers",
    label: "Customers",
    items: [
      { href: "/borrowers", label: "Borrowers", icon: UserRound, module: "borrowers" },
      { href: "/documents", label: "Documents", icon: FileText, module: "documents" },
      { href: "/borrower-portal", label: "Borrower portal", icon: Smartphone, module: "portal" },
    ],
  },
  {
    key: "lending",
    label: "Lending",
    items: [
      { href: "/applications", label: "Applications", icon: ClipboardList, module: "applications" },
      { href: "/approvals", label: "Approvals", icon: Gavel, module: "approvals" },
      { href: "/loans", label: "Loans", icon: Landmark, module: "loans" },
      { href: "/collateral", label: "Collateral", icon: Shield, module: "collateral" },
      { href: "/pawn", label: "Pawn", icon: Gem, module: "pawn" },
      { href: "/products", label: "Loan Products", icon: Package, module: "products" },
      { href: "/calculator", label: "Loan Calculator", icon: Calculator, module: "calculator" },
    ],
  },
  {
    key: "servicing",
    label: "Servicing",
    items: [
      { href: "/disbursements", label: "Disbursements", icon: HandCoins, module: "disbursements" },
      { href: "/repayments", label: "Repayments", icon: Coins, module: "repayments" },
      { href: "/cashier", label: "Cashier sessions", icon: Vault, module: "cashier" },
      { href: "/collections", label: "Collections", icon: Siren, module: "collections" },
      { href: "/write-offs", label: "Write-offs", icon: FileX2, module: "writeoffs" },
      { href: "/gateway", label: "Payment gateway", icon: Webhook, module: "gateway" },
    ],
  },
  {
    key: "finance",
    label: "Finance",
    items: [
      { href: "/accounting", label: "Accounting", icon: BookOpen, module: "accounting" },
      { href: "/provisioning", label: "Provisioning", icon: Scale, module: "accounting" },
      { href: "/bank-reconciliation", label: "Bank reconciliation", icon: Banknote, module: "accounting" },
      { href: "/rate-indexes", label: "Rate indexes", icon: Percent, module: "accounting" },
      { href: "/reports", label: "Reports", icon: BarChart3, module: "reports" },
    ],
  },
  // __MODULE_NAV_GROUPS__  (insert one group per SRS navigation group here)
  {
    key: "admin",
    label: "Administration",
    items: [
      { href: "/users", label: "Users & Roles", icon: Users, module: "users" },
      { href: "/approval-limits", label: "Approval limits", icon: KeyRound, module: "users" },
      { href: "/organisation", label: "Organisation", icon: Building, module: "settings" },
      { href: "/templates", label: "Document Templates", icon: FileStack, module: "templates" },
      { href: "/communications", label: "Communications", icon: Mail, module: "communications" },
      { href: "/audit-logs", label: "Audit Log", icon: ScrollText, module: "audit" },
      { href: "/notifications", label: "Notifications", icon: Bell, module: "notifications" },
      { href: "/settings", label: "Settings", icon: Settings, module: "settings" },
      { href: "/go-live", label: "Go-live", icon: Rocket, module: "golive" },
    ],
  },
];

// Quick-create menu in the top bar. Pages open their create modal when `?create=1` is present.
export const QUICK_ACTIONS: { href: string; label: string; module: string }[] = [
  { href: "/borrowers?create=1", label: "Register Borrower", module: "borrowers" },
  { href: "/applications?create=1", label: "New application", module: "applications" },
  { href: "/collateral?create=1", label: "Register collateral", module: "collateral" },
  { href: "/repayments?create=1", label: "Record repayment", module: "repayments" },
  { href: "/products?create=1", label: "New product", module: "products" },
  { href: "/users?create=1", label: "New User", module: "users" },
];

// Global search (Ctrl+K): a query starting with a document prefix jumps to that list page.
export const SEARCH_PREFIX_ROUTES: { prefix: string; href: string }[] = [
  { prefix: "C-", href: "/borrowers" },
  { prefix: "APP-", href: "/applications" },
  { prefix: "CL-", href: "/collateral" },
  { prefix: "L-", href: "/loans" },
  { prefix: "DSB-", href: "/disbursements" },
  { prefix: "RCP-", href: "/repayments" },
  { prefix: "JE-", href: "/accounting" },
  { prefix: "WV-", href: "/collections?tab=waivers" },
  { prefix: "RF-", href: "/collections?tab=refunds" },
  { prefix: "MOD-", href: "/collections?tab=modifications" },
  { prefix: "SQ-", href: "/loans" },
];
// Fallback list page for free-text searches.
export const SEARCH_FALLBACK_ROUTE = "/borrowers";

export const ROLE_BADGE_ICON = ShieldCheck;
