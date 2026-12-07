// Shared LMS helpers: dates (DD/MM/YYYY, FR-ORG-008), money by currency, enums used by several pages.
import { ApiError } from "@/lib/api";

export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = iso.slice(0, 10).split("-");
  return d.length === 3 ? `${d[2]}/${d[1]}/${d[0]}` : iso;
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const tz = d.toLocaleString("en-GB", { timeZone: "Asia/Phnom_Penh", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  return tz.replace(",", "");
}

/** Amounts arrive as decimal strings from the API; never re-calculated here. */
export function fmtMoney(amount: string | number | null | undefined, currency: string = "USD"): string {
  if (amount === null || amount === undefined || amount === "") return "—";
  const n = Number(amount);
  if (!Number.isFinite(n)) return String(amount);
  const sign = n < 0 ? "-" : "";
  if (currency === "KHR") return `${sign}៛${new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(Math.abs(n))}`;
  return `${sign}$${new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Math.abs(n))}`;
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const det = e.details;
    if (Array.isArray(det) && det.length) {
      const lines = det.map((d: { message?: string; field?: string }) => d?.message).filter(Boolean);
      if (lines.length) return `${e.message}: ${lines.join("; ")}`;
    }
    return e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

export const BORROWER_STATUSES = ["PROSPECT", "ACTIVE", "INACTIVE", "BLACKLISTED", "DECEASED"] as const;
export const ID_TYPES = ["NATIONAL_ID", "PASSPORT", "FAMILY_BOOK", "RESIDENCE_BOOK", "DRIVING_LICENCE", "OTHER"] as const;
export const ID_TYPE_LABEL: Record<string, string> = {
  NATIONAL_ID: "Khmer national ID card",
  PASSPORT: "Passport",
  FAMILY_BOOK: "Family book",
  RESIDENCE_BOOK: "Residence book",
  DRIVING_LICENCE: "Driving licence",
  OTHER: "Other document",
};
export const ADDRESS_PARTS = [
  ["house", "House no."],
  ["street", "Street"],
  ["village", "Village (Phum)"],
  ["commune", "Commune / Sangkat"],
  ["district", "District / Khan"],
  ["province", "Province / City"],
] as const;

export function addressLine(a: Record<string, string> | undefined, lang: "en" | "km"): string {
  if (!a) return "—";
  const parts = ADDRESS_PARTS.map(([k]) => (lang === "km" && a[`${k}_km`]) || a[k]).filter(Boolean);
  return parts.length ? parts.join(", ") : "—";
}

export const FREQUENCIES = ["WEEKLY", "BIWEEKLY", "MONTHLY", "QUARTERLY", "AT_MATURITY"] as const;
export const AMORTISATIONS = ["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET"] as const;
export const INTEREST_METHODS = ["REDUCING", "FLAT", "SIMPLE"] as const;
export const DAY_COUNTS = ["30/360", "ACT/365", "ACT/366", "ACT/ACT"] as const;
export const GRACE_TYPES = ["NONE", "PRINCIPAL", "FULL_CAPITALISED"] as const;
export const PRODUCT_TYPES = ["PERSONAL", "BUSINESS", "EMPLOYEE", "SECURED", "UNSECURED", "INSTALLMENT", "BULLET", "PAWN_BACKED"] as const;

export const LABELS: Record<string, string> = {
  REDUCING: "Reducing balance",
  FLAT: "Flat rate",
  SIMPLE: "Simple interest",
  EQUAL_INSTALLMENT: "Equal installments",
  EQUAL_PRINCIPAL: "Equal principal",
  INTEREST_ONLY: "Interest only",
  BULLET: "Bullet",
  WEEKLY: "Weekly",
  BIWEEKLY: "Every two weeks",
  MONTHLY: "Monthly",
  QUARTERLY: "Quarterly",
  AT_MATURITY: "At maturity",
  NONE: "None",
  PRINCIPAL: "Principal grace",
  FULL_CAPITALISED: "Full grace, interest capitalised",
  "30/360": "30/360",
  "ACT/365": "Actual/365",
  "ACT/366": "Actual/366",
  "ACT/ACT": "Actual/actual",
  INDIVIDUAL: "Individual",
  BUSINESS: "Business",
};

/** Tones for LMS statuses on top of the template's statusTone(). */
export function lmsTone(status: string): "slate" | "blue" | "emerald" | "amber" | "rose" | "indigo" {
  const s = status.toUpperCase();
  if (["ACTIVE", "CONFIRMED", "RESOLVED", "APPROVED", "ACCEPTED", "EXECUTED", "PASS", "VERIFIED", "FULFILLED", "PLEDGED", "IN_CUSTODY", "COMPLETED", "POSTED", "PAID", "KEPT", "SENT", "REACHED", "CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "USED", "SIGNED_OFF", "MIGRATED", "VALID", "REDEEMED", "SOLD", "MATCHED", "VALUED", "RECONCILED", "ADJUSTED", "APPLIED"].includes(s)) return "emerald";
  if (["REQUESTED", "AUTHORISED", "TRANSFER_PENDING", "RUNNING", "DUE", "PARTIAL"].includes(s)) return "indigo";
  if (["OVERDUE", "PARTIAL_OVERDUE", "REVERSED", "BROKEN", "REFUSED", "WRITTEN_OFF", "BLOCKED", "DIFFERENCES", "MISSING", "DAMAGED", "DISPOSAL_APPROVED", "PROVIDER_REVERSED"].includes(s)) return "rose";
  if (["ISSUED", "QUEUED", "PROMISE", "PARTLY_KEPT", "INSPECTED", "TICKETED"].includes(s)) return "blue";
  if (["NOTICE_SENT", "DISPOSAL_PENDING", "UNMATCHED", "ADJUSTMENT_PENDING"].includes(s)) return "amber";
  if (["SCHEDULED"].includes(s)) return "blue";
  if (["REVOKED", "DISCARDED"].includes(s)) return "slate";
  if (["REFUNDED", "REVERSAL"].includes(s)) return "slate";
  if (["DISPOSED"].includes(s)) return "slate";
  if (["PENDING_REVIEW", "MANUAL_REVIEW", "WARN"].includes(s)) return "amber";
  if (["VALIDATED"].includes(s)) return "blue";
  if (["FAIL", "ERROR"].includes(s)) return "rose";
  if (["CLOSED"].includes(s)) return "slate";
  if (["PROSPECT", "DRAFT", "SUBMITTED", "GENERATED", "REGISTERED", "PROPOSED"].includes(s)) return "blue";
  if (["UNDER_REVIEW", "PENDING_CREDIT_ASSESSMENT", "UNDER_VERIFICATION"].includes(s)) return "indigo";
  if (["PENDING", "PENDING_APPROVAL", "OPEN", "PENDING_OWNER_APPROVAL", "PENDING_DOCUMENTS", "PENDING_ACCEPTANCE", "ESCALATED", "WARN", "RELEASE_AUTHORISED"].includes(s)) return "amber";
  if (["BLACKLISTED", "REJECTED", "RETIRED", "DECEASED", "LOCKED", "CANCELLED", "FAIL", "FAILED"].includes(s)) return "rose";
  if (["SUPERSEDED", "INACTIVE", "WITHDRAWN", "EXPIRED", "RELEASED", "SUBSTITUTED", "WAIVED"].includes(s)) return "slate";
  return "slate";
}

export const APPLICATION_STATUSES = [
  "DRAFT", "SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS", "PENDING_CREDIT_ASSESSMENT", "PENDING_APPROVAL",
  "APPROVED", "REJECTED", "WITHDRAWN", "EXPIRED",
] as const;
export const COLLATERAL_TYPES = ["LAND_TITLE", "VEHICLE", "MOTORCYCLE", "JEWELLERY", "ELECTRONICS", "EQUIPMENT", "DEPOSIT", "OTHER"] as const;
export const VALUATION_METHODS = ["MARKET_COMPARISON", "PURCHASE_PRICE", "APPRAISER_REPORT", "WEIGHT_PURITY"] as const;
export const GENERATED_DOC_TYPES = [
  "LOAN_AGREEMENT", "REPAYMENT_SCHEDULE", "DISBURSEMENT_AUTHORISATION", "BORROWER_ACKNOWLEDGEMENT", "COLLATERAL_RECEIPT",
  "GUARANTOR_AGREEMENT",
] as const;

/** English labels for workflow codes; Khmer comes from km.json through tr(). */
export const STATUS_LABEL: Record<string, string> = {
  ELECTRONICS: "Electronics", INSPECTED: "Inspected", VALUED: "Valued", TICKETED: "Ticket issued", NOTICE_SENT: "Notice sent", NOTICE: "Notice sent",
  DISPOSAL_PENDING: "Disposal pending", DISPOSAL_APPROVED: "Disposal approved", REDEEMED: "Redeemed", PARTIAL_REDEMPTION: "Partial redemption", DISPOSED: "Disposed",
  SOLD: "Sold", MATCHED: "Matched", DIFFERENCES: "Differences", MISSING: "Missing", DAMAGED: "Damaged", EXTENDED: "Renewed", MOVED: "Moved",
  RECOVERY: "Recovery", UNMATCHED: "Unmatched", REFUNDED: "Refunded to payer", PROVIDER_REVERSED: "Reversed by provider", ALLOWANCE: "Allowance method", DIRECT: "Direct write-off",
  VALIDATED: "Validated", SIGNED_OFF: "Signed off", MIGRATED: "Migrated", VALID: "Valid", MANUAL_REVIEW: "Manual review", ERROR: "Error",
  DRAFT: "Draft", SUBMITTED: "Submitted", UNDER_REVIEW: "Under review", PENDING_DOCUMENTS: "Pending documents",
  PENDING_CREDIT_ASSESSMENT: "Pending credit assessment", PENDING_APPROVAL: "Pending approval", APPROVED: "Approved",
  REJECTED: "Rejected", WITHDRAWN: "Withdrawn", EXPIRED: "Expired", ESCALATED: "Escalated",
  PENDING_ACCEPTANCE: "Pending acceptance", ACCEPTED: "Accepted", CANCELLED: "Cancelled", PENDING_DISBURSEMENT: "Pending disbursement",
  GENERATED: "Generated", SUPERSEDED: "Superseded", EXECUTED: "Executed", RETIRED: "Retired",
  REGISTERED: "Registered", UNDER_VERIFICATION: "Under verification", PLEDGED: "Pledged", IN_CUSTODY: "In custody",
  RELEASE_AUTHORISED: "Release authorised", RELEASED: "Released", SUBSTITUTED: "Substituted", PROPOSED: "Proposed",
  ACTIVE: "Active", OPEN: "Open", FULFILLED: "Fulfilled", WAIVED: "Waived", PENDING: "Pending", PASS: "Pass", WARN: "Warning",
  FAIL: "Fail", VERIFIED: "Verified", FAILED: "Failed",
  RECONCILED: "Reconciled", ADJUSTED: "Booked by adjustment", ADJUSTMENT_PENDING: "Adjustment pending", SCHEDULED: "Scheduled", REVOKED: "Revoked",
  DISCARDED: "Discarded",
  LOAN_AGREEMENT: "Loan agreement", REPAYMENT_SCHEDULE: "Repayment schedule", DISBURSEMENT_AUTHORISATION: "Disbursement authorisation",
  BORROWER_ACKNOWLEDGEMENT: "Borrower acknowledgement", COLLATERAL_RECEIPT: "Collateral receipt", GUARANTOR_AGREEMENT: "Guarantor agreement",
  LAND_TITLE: "Land title", VEHICLE: "Vehicle", MOTORCYCLE: "Motorcycle", JEWELLERY: "Jewellery", EQUIPMENT: "Equipment",
  DEPOSIT: "Deposit", OTHER: "Other",
  MARKET_COMPARISON: "Market comparison", PURCHASE_PRICE: "Purchase price", APPRAISER_REPORT: "Appraiser report",
  WEIGHT_PURITY: "Weight and purity",
  APPROVE: "Approve", CONDITIONAL_APPROVE: "Approve with conditions", REJECT: "Reject", ESCALATE: "Escalate",
  APPROVE_WITH_CONDITIONS: "Approve with conditions", PRE_DISBURSEMENT: "Before disbursement", POST_DISBURSEMENT: "After disbursement",
  EN: "English", KM: "Khmer", BILINGUAL: "Bilingual", WET: "Wet signature", ELECTRONIC: "Electronic acknowledgement",
  FULL: "Full", LIMITED: "Limited",
  REQUESTED: "Requested", AUTHORISED: "Authorised", TRANSFER_PENDING: "Transfer pending", CONFIRMED: "Confirmed", REVERSED: "Reversed",
  COMPLETED: "Completed", PENDING_REVIEW: "Pending review", CLOSED: "Closed", POSTED: "Posted", RUNNING: "Running",
  PAID: "Paid", DUE: "Due today", OVERDUE: "Overdue", PARTIAL: "Partly paid", PARTIAL_OVERDUE: "Partly paid, overdue",
  CASH: "Cash", BANK_TRANSFER: "Bank transfer", WALLET: "Mobile wallet", UNAPPLIED: "Unapplied credit",
  PRINCIPAL: "Principal", INTEREST: "Interest", FEE: "Fee", PENALTY: "Penalty", INTEREST_ACCRUED: "Interest accrued",
  INTEREST_DUE: "Interest due", WRONG_LOAN: "Wrong loan", WRONG_AMOUNT: "Wrong amount", RETURNED: "Returned by bank",
  DUPLICATE: "Duplicate", DISBURSEMENT: "Disbursement", FEE_CHARGED: "Fee charged", FEE_DEDUCTED: "Fee deducted",
  REPAYMENT_ALLOCATION: "Repayment allocation", UNAPPLIED_IN: "Unapplied in", UNAPPLIED_OUT: "Unapplied applied", REVERSAL: "Reversal",
  PENALTY_CHARGED: "Penalty charged", REPAYMENT: "Repayment", ACCRUAL: "Interest accrual", BILLING: "Interest billing",
  MANUAL: "Manual journal", CASH_VARIANCE: "Cash variance", REPAYMENT_REVERSAL: "Repayment reversal",
  DISBURSEMENT_REVERSAL: "Disbursement reversal", ASSET: "Asset", CONTRA_ASSET: "Contra-asset", LIABILITY: "Liability",
  EQUITY: "Equity", REVENUE: "Revenue", EXPENSE: "Expense", MEMO: "Memo",
  CLOSED_PAID: "Closed, paid in full", CLOSED_EARLY_SETTLEMENT: "Closed, settled early", WRITTEN_OFF: "Written off",
  ISSUED: "Issued", USED: "Used", BROKEN: "Broken", KEPT: "Kept", PARTLY_KEPT: "Partly kept", QUEUED: "Queued", SENT: "Sent", BLOCKED: "Blocked",
  PHONE: "Phone call", VISIT: "Visit", SMS: "SMS", LETTER: "Letter", EMAIL: "Email",
  BORROWER: "Borrower", CO_BORROWER: "Co-borrower", GUARANTOR: "Guarantor", REFERENCE: "Reference",
  REACHED: "Reached", NO_ANSWER: "No answer", PROMISE: "Promise to pay", REFUSED: "Refused to pay", WRONG_NUMBER: "Wrong number",
  RESCHEDULE: "Reschedule", EXTENSION: "Term extension", RATE_AMENDMENT: "Rate amendment", RESTRUCTURE: "Restructure", REFINANCE: "Refinance",
  RATE_RESET: "Rate reset (index)", USD: "USD", KHR: "KHR", A4: "A4", TRANCHE: "Tranche disbursement", APPLIED: "Applied",
  KEEP_DUE: "Keep overdue amounts due", SPREAD: "Spread overdue amounts", CAPITALISE: "Capitalise overdue amounts",
  WET_SIGNATURE: "Wet signature", THUMBPRINT: "Thumbprint", OVERDUE_INSTALLMENT: "Overdue principal and interest",
  OVERDUE_PRINCIPAL: "Overdue principal", DUE_REMINDER: "Repayment reminder", OVERDUE_NOTICE: "Overdue notice",
  PAYMENT_RECEIVED: "Payment received", LOAN_CLOSED: "Loan closed", PRINCIPAL_OUTSTANDING: "Principal outstanding",
  FEES_OUTSTANDING: "Fees outstanding", PENALTIES_OUTSTANDING: "Penalties outstanding",
};

/** Idempotency-Key header for financial commands (§15.1); keep the key for retries of the same action. */
export function idem(key?: string): Record<string, string> {
  const k = key ?? (typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);
  return { "Idempotency-Key": k };
}

export function statusLabel(code?: string | null): string {
  if (!code) return "—";
  return STATUS_LABEL[code] ?? LABELS[code] ?? code.charAt(0) + code.slice(1).toLowerCase().replaceAll("_", " ");
}

/** Audit entity types are model names (PawnVaultCount) or codes (BORROWER): show them as words to translate. */
export function entityLabel(name?: string | null): string {
  if (!name) return "—";
  if (/^[A-Z0-9_]+$/.test(name)) return statusLabel(name);
  const words = name.replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/([A-Z])([A-Z][a-z])/g, "$1 $2").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
