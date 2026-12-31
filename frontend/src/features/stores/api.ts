import { api } from "../../shared/api/client";

function postJson<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method: "POST",
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
}

export type StoreLocation = { id: string; code: string; name: string; kind: string; is_active: boolean };
export type VendorRecord = { id: string; code: string; name: string; tax_number: string; contact_phone: string; contact_email: string; is_active: boolean };
export type InventoryItemRecord = {
  id: string; sku: string; name: string; generic_name: string; category: string;
  purchase_unit: string; issue_unit: string; conversion_factor: string;
  min_level: string; max_level: string; reorder_level: string;
  abc_class: string; ved_class: string; is_narcotic: boolean; is_high_alert: boolean; is_lasa: boolean; is_active: boolean;
};
export type StockBalance = {
  store_id: string; store_code: string; store_name: string;
  item_id: string; sku: string; item_name: string; issue_unit: string; reorder_level: string;
  batch_id: string; batch_no: string; expiry_date: string | null; mrp: string; unit_cost: string; qty_on_hand: string;
};
export type StockLedgerRow = {
  id: string; store_code: string; sku: string; item_name: string; batch_no: string;
  movement_type: string; qty_delta: string; unit_cost: string; reference_type: string; reference_id: string;
  reason: string; actor: string | null; created_at: string;
};
export type PurchaseOrderRecord = {
  id: string; po_number: string; store_id: string; store_code: string; vendor_id: string; vendor_name: string;
  status: string; total_amount: string; notes: string; created_at: string; approved_at: string | null;
  lines: { id: string; item_id: string; sku: string; item_name: string; qty_ordered: string; qty_received: string; unit_cost: string }[];
};
export type GrnRecord = {
  id: string; grn_number: string; store_code: string; vendor_name: string; invoice_no: string; qc_passed: boolean; received_at: string;
};
export type IndentRecord = {
  id: string; indent_number: string; from_store_id: string; from_store_code: string;
  to_store_id: string; to_store_code: string; status: string; created_at: string; issued_at: string | null;
  lines: { id: string; item_id: string; sku: string; item_name: string; qty_requested: string; qty_issued: string }[];
};
export type StockSummary = {
  balances: StockBalance[];
  reorder_alerts: { item_id: string; sku: string; name: string; abc_class: string; ved_class: string; qty_on_hand: string; reorder_level: string }[];
  near_expiry: StockBalance[];
};

export const fetchStores = () => api<StoreLocation[]>("/api/v1/stores/locations/");
export const createStore = (body: { code: string; name: string; kind: string }) =>
  postJson<StoreLocation>("/api/v1/stores/locations/", body);
export const fetchVendors = () => api<VendorRecord[]>("/api/v1/stores/vendors/");
export const createVendor = (body: { code: string; name: string; tax_number?: string; contact_phone?: string }) =>
  postJson<VendorRecord>("/api/v1/stores/vendors/", body);
export const fetchItems = () => api<InventoryItemRecord[]>("/api/v1/stores/items/");
export const createItem = (body: Record<string, unknown>) =>
  postJson<InventoryItemRecord>("/api/v1/stores/items/", body);
export const fetchStockSummary = (storeId?: string) =>
  api<StockSummary>(`/api/v1/stores/stock/${storeId ? `?store_id=${encodeURIComponent(storeId)}` : ""}`);
export const fetchLedger = (batchNo?: string) =>
  api<StockLedgerRow[]>(`/api/v1/stores/ledger/${batchNo ? `?batch_no=${encodeURIComponent(batchNo)}` : ""}`);
export const fetchPurchaseOrders = () => api<PurchaseOrderRecord[]>("/api/v1/stores/purchase-orders/");
export const createPurchaseOrder = (body: Record<string, unknown>) =>
  postJson<PurchaseOrderRecord>("/api/v1/stores/purchase-orders/", body);
export const approvePurchaseOrder = (poId: string) =>
  postJson<PurchaseOrderRecord>(`/api/v1/stores/purchase-orders/${poId}/approve/`);
export const fetchGrns = () => api<GrnRecord[]>("/api/v1/stores/grns/");
export const createGrn = (body: Record<string, unknown>) =>
  postJson<{ id: string; grn_number: string }>("/api/v1/stores/grns/", body);
export const fetchIndents = () => api<IndentRecord[]>("/api/v1/stores/indents/");
export const createIndent = (body: Record<string, unknown>) =>
  postJson<IndentRecord>("/api/v1/stores/indents/", body);
export const issueIndent = (indentId: string) =>
  postJson<IndentRecord>(`/api/v1/stores/indents/${indentId}/issue/`);

export type BatchRecord = {
  id: string; item_id: string; sku: string; item_name: string; vendor_name: string | null;
  batch_no: string; expiry_date: string | null; unit_cost: string; mrp: string;
};
export type BatchCorrectionRecord = {
  id: string; batch_id: string; batch_no: string; sku: string; item_name: string;
  status: "pending" | "approved" | "rejected";
  old_expiry_date: string | null; old_unit_cost: string; old_mrp: string;
  new_expiry_date: string | null; new_unit_cost: string; new_mrp: string;
  reason: string; requested_by: string | null; created_at: string;
  decided_by_username: string | null; decided_at: string | null; decision_note: string;
};
export const fetchBatches = () => api<BatchRecord[]>("/api/v1/stores/batches/");
export const fetchBatchCorrections = () => api<BatchCorrectionRecord[]>("/api/v1/stores/batch-corrections/");
export const requestBatchCorrection = (body: {
  batch_id: string; expiry_date?: string | null; unit_cost?: string; mrp?: string; reason: string;
}) => postJson<BatchCorrectionRecord>("/api/v1/stores/batch-corrections/", body);
export const decideBatchCorrection = (correctionId: string, body: { approve: boolean; decision_note?: string }) =>
  postJson<BatchCorrectionRecord>(`/api/v1/stores/batch-corrections/${correctionId}/decide/`, body);
