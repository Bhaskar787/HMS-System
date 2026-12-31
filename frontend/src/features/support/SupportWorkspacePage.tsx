import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Badge, Button, Card, DataTable, EmptyState, LoadingState, PageHeader, SelectInput, TextInput } from "../../shared/components/ui";
import { formatHospitalDateTime } from "../../shared/formatting";
import {
  actOnAmbulanceTrip,
  actOnBreakdownTicket,
  borrowMrdFolder,
  completeBiomedicalSchedule,
  completeCssdCycle,
  createAmbulanceVehicle,
  createBiomedicalAsset,
  createBiomedicalSchedule,
  createBirthRegister,
  createCleaningTask,
  createCssdMachine,
  createCssdTray,
  createDeathRegister,
  createDietType,
  createFeedbackEntry,
  createLaundryBatch,
  createMrdFolder,
  dispatchAmbulanceTrip,
  fetchAmbulanceTrips,
  fetchAmbulanceVehicles,
  fetchBiomedicalAssets,
  fetchBiomedicalSchedules,
  fetchBirthRegister,
  fetchBreakdownTickets,
  fetchCleaningTasks,
  fetchCodingReviews,
  fetchCssdCycles,
  fetchCssdIssues,
  fetchCssdMachines,
  fetchCssdTrays,
  fetchDeathRegister,
  fetchDietOrders,
  fetchDietTypes,
  fetchFeedbackConfig,
  fetchFeedbackEntries,
  fetchKitchenMeals,
  fetchLaundryBatches,
  fetchMrdFolders,
  issueCssdTray,
  openBreakdownTicket,
  placeDietOrder,
  recordMealDelivery,
  returnCssdTray,
  returnMrdFolder,
  saveCodingReview,
  saveFeedbackConfig,
  startCssdCycle,
  stopDietOrder,
  transitionCleaningTask,
  transitionLaundryBatch,
  updateFeedbackEntry,
  type AmbulanceTrip,
  type AmbulanceVehicle,
  type BirthRegisterRow,
  type BreakdownTicket,
  type CleaningTask,
  type CodingReview,
  type DeathRegisterRow,
  type DietOrder,
  type DietType,
  type EquipmentAsset,
  type FeedbackConfig,
  type FeedbackEntry,
  type InstrumentTray,
  type KitchenMealRow,
  type LaundryBatch,
  type MaintenanceSchedule,
  type RecordFolder,
  type SterilisationCycle,
  type SteriliserMachine,
  type TrayIssue,
} from "./api";
import { badgeToneForStatus, canWriteSupportSection, nextHousekeepingStatus, visibleSupportSections, type SupportSectionKey } from "./presentation";

export default function SupportWorkspacePage() {
  const { user, facility } = useAuth();
  const sections = visibleSupportSections(user);
  const [activeTab, setActiveTab] = useState<SupportSectionKey | null>(() => sections[0]?.key ?? null);
  const currentTab = sections.some((s) => s.key === activeTab) ? activeTab : (sections[0]?.key ?? null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // CSSD state
  const [machines, setMachines] = useState<SteriliserMachine[]>([]);
  const [trays, setTrays] = useState<InstrumentTray[]>([]);
  const [cycles, setCycles] = useState<SterilisationCycle[]>([]);
  const [issues, setIssues] = useState<TrayIssue[]>([]);
  const [machineForm, setMachineForm] = useState({ code: "", name: "", machine_type: "autoclave" });
  const [trayForm, setTrayForm] = useState({ code: "", name: "", item_summary: "" });
  const [cycleForm, setCycleForm] = useState({ machine_id: "", tray_id: "", temperature_c: "134", pressure_kpa: "210" });
  const [issueForm, setIssueForm] = useState({ tray_id: "", destination_label: "", issued_to_name: "" });

  // Dietary state
  const [dietTypes, setDietTypes] = useState<DietType[]>([]);
  const [dietOrders, setDietOrders] = useState<DietOrder[]>([]);
  const [kitchenMeals, setKitchenMeals] = useState<KitchenMealRow[]>([]);
  const [mealSlot, setMealSlot] = useState("lunch");
  const [dietTypeForm, setDietTypeForm] = useState({ code: "", name: "", description: "", is_npo: false });
  const [dietOrderForm, setDietOrderForm] = useState({ admission_id: "", diet_type_id: "", allergies_note: "", meal_notes: "" });

  // Housekeeping state
  const [tasks, setTasks] = useState<CleaningTask[]>([]);
  const [batches, setBatches] = useState<LaundryBatch[]>([]);
  const [taskForm, setTaskForm] = useState({ area_name: "", priority: "routine", notes: "" });
  const [laundryForm, setLaundryForm] = useState({ item_description: "", sent_count: "10", notes: "" });

  // Ambulance state
  const [vehicles, setVehicles] = useState<AmbulanceVehicle[]>([]);
  const [trips, setTrips] = useState<AmbulanceTrip[]>([]);
  const [vehicleForm, setVehicleForm] = useState({ code: "", plate_number: "", vehicle_type: "bls" });
  const [tripForm, setTripForm] = useState({ vehicle_id: "", pickup_location: "", drop_location: "", start_odometer: "0", crew_notes: "" });
  const [endOdometers, setEndOdometers] = useState<Record<string, string>>({});

  // Biomedical state
  const [assets, setAssets] = useState<EquipmentAsset[]>([]);
  const [schedules, setSchedules] = useState<MaintenanceSchedule[]>([]);
  const [tickets, setTickets] = useState<BreakdownTicket[]>([]);
  const [assetForm, setAssetForm] = useState({ asset_tag: "", name: "", serial_number: "", vendor_name: "", calibration_due_date: "" });
  const [pmForm, setPmForm] = useState({ asset_id: "", title: "", interval_days: "90", next_due_on: "" });
  const [ticketForm, setTicketForm] = useState({ asset_id: "", reported_issue: "", priority: "medium" });
  const [resolutionNotes, setResolutionNotes] = useState<Record<string, string>>({});

  // MRD state
  const [folders, setFolders] = useState<RecordFolder[]>([]);
  const [reviews, setReviews] = useState<CodingReview[]>([]);
  const [births, setBirths] = useState<BirthRegisterRow[]>([]);
  const [deaths, setDeaths] = useState<DeathRegisterRow[]>([]);
  const [folderForm, setFolderForm] = useState({ patient_id: "", current_location: "" });
  const [borrowDue, setBorrowDue] = useState<Record<string, string>>({});
  const [reviewForm, setReviewForm] = useState({ encounter_id: "", icd_code: "", icd_desc: "", sign_off: true });
  const [birthForm, setBirthForm] = useState({ newborn_name: "", sex: "F", birth_datetime: "", weight_grams: "3000", delivery_type: "" });
  const [deathForm, setDeathForm] = useState({ deceased_name: "", sex: "M", death_datetime: "", cause_of_death: "" });

  // Feedback state
  const [feedbackCfg, setFeedbackCfg] = useState<FeedbackConfig>({ praise_sla_hours: 72, complaint_sla_hours: 24, grievance_sla_hours: 8 });
  const [feedbackEntries, setFeedbackEntries] = useState<FeedbackEntry[]>([]);
  const [feedbackForm, setFeedbackForm] = useState({ entry_type: "complaint", category: "", summary: "", submitter_name: "", details: "" });
  const [feedbackResponses, setFeedbackResponses] = useState<Record<string, string>>({});

  const fetchTabData = useCallback(async (tab: SupportSectionKey) => {
    if (tab === "cssd") {
      const [m, t, c, i] = await Promise.all([fetchCssdMachines(), fetchCssdTrays(), fetchCssdCycles(), fetchCssdIssues()]);
      setMachines(m); setTrays(t); setCycles(c); setIssues(i);
    } else if (tab === "dietary") {
      const [dt, doRows, km] = await Promise.all([fetchDietTypes(), fetchDietOrders(), fetchKitchenMeals(mealSlot)]);
      setDietTypes(dt); setDietOrders(doRows); setKitchenMeals(km);
    } else if (tab === "housekeeping") {
      const [tk, lb] = await Promise.all([fetchCleaningTasks(), fetchLaundryBatches()]);
      setTasks(tk); setBatches(lb);
    } else if (tab === "ambulance") {
      const [v, tr] = await Promise.all([fetchAmbulanceVehicles(), fetchAmbulanceTrips()]);
      setVehicles(v); setTrips(tr);
    } else if (tab === "biomedical") {
      const [a, s, tk] = await Promise.all([fetchBiomedicalAssets(), fetchBiomedicalSchedules(), fetchBreakdownTickets()]);
      setAssets(a); setSchedules(s); setTickets(tk);
    } else if (tab === "mrd") {
      const [f, r, b, d] = await Promise.all([fetchMrdFolders(), fetchCodingReviews(), fetchBirthRegister(), fetchDeathRegister()]);
      setFolders(f); setReviews(r); setBirths(b); setDeaths(d);
    } else if (tab === "feedback") {
      const [cfg, entries] = await Promise.all([fetchFeedbackConfig(), fetchFeedbackEntries()]);
      setFeedbackCfg(cfg); setFeedbackEntries(entries);
    }
  }, [mealSlot]);

  const loadTab = useCallback(async (tab: SupportSectionKey) => {
    setLoading(true);
    setError(null);
    try {
      await fetchTabData(tab);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load support data.");
    } finally {
      setLoading(false);
    }
  }, [fetchTabData]);

  useEffect(() => {
    if (!currentTab) return;
    let active = true;
    const loadPromise =
      currentTab === "cssd"
        ? Promise.all([fetchCssdMachines(), fetchCssdTrays(), fetchCssdCycles(), fetchCssdIssues()]).then(([m, t, c, i]) => {
            if (!active) return;
            setMachines(m); setTrays(t); setCycles(c); setIssues(i);
          })
        : currentTab === "dietary"
          ? Promise.all([fetchDietTypes(), fetchDietOrders(), fetchKitchenMeals(mealSlot)]).then(([dt, doRows, km]) => {
              if (!active) return;
              setDietTypes(dt); setDietOrders(doRows); setKitchenMeals(km);
            })
          : currentTab === "housekeeping"
            ? Promise.all([fetchCleaningTasks(), fetchLaundryBatches()]).then(([tk, lb]) => {
                if (!active) return;
                setTasks(tk); setBatches(lb);
              })
            : currentTab === "ambulance"
              ? Promise.all([fetchAmbulanceVehicles(), fetchAmbulanceTrips()]).then(([v, tr]) => {
                  if (!active) return;
                  setVehicles(v); setTrips(tr);
                })
              : currentTab === "biomedical"
                ? Promise.all([fetchBiomedicalAssets(), fetchBiomedicalSchedules(), fetchBreakdownTickets()]).then(([a, s, tk]) => {
                    if (!active) return;
                    setAssets(a); setSchedules(s); setTickets(tk);
                  })
                : currentTab === "mrd"
                  ? Promise.all([fetchMrdFolders(), fetchCodingReviews(), fetchBirthRegister(), fetchDeathRegister()]).then(([f, r, b, d]) => {
                      if (!active) return;
                      setFolders(f); setReviews(r); setBirths(b); setDeaths(d);
                    })
                  : Promise.all([fetchFeedbackConfig(), fetchFeedbackEntries()]).then(([cfg, entries]) => {
                      if (!active) return;
                      setFeedbackCfg(cfg); setFeedbackEntries(entries);
                    });

    void loadPromise
      .then(() => { if (active) setError(null); })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load support data."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [currentTab, facility, mealSlot]);

  async function runAction(tab: SupportSectionKey, task: () => Promise<void>, okMessage: string) {
    setError(null);
    setNotice(null);
    try {
      await task();
      setNotice(okMessage);
      await loadTab(tab);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  if (!sections.length || !currentTab) {
    return (
      <div className="page-stack">
        <PageHeader eyebrow="SUPPORT SERVICES" title="Support operations" />
        <Card><EmptyState title="No support modules available" description="Enable a support module and grant read access to view this workspace." /></Card>
      </div>
    );
  }

  const canWrite = canWriteSupportSection(user, currentTab);

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="SUPPORT SERVICES"
        title="Support operations"
        description="Manage CSSD sterilisation, dietary kitchen lists, housekeeping & laundry, ambulance dispatch, biomedical assets, MRD registers, and feedback SLAs."
      />

      <div className="rbac-tabs" role="tablist" aria-label="Support service sections">
        {sections.map((section) => (
          <button
            key={section.key}
            type="button"
            role="tab"
            aria-selected={currentTab === section.key}
            className={`rbac-tab ${currentTab === section.key ? "active" : ""}`}
            onClick={() => { setNotice(null); setError(null); setActiveTab(section.key); }}
          >
            {section.label}
          </button>
        ))}
      </div>

      {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}
      {notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
      {loading && <Card><LoadingState label="Loading support workspace…" /></Card>}

      {!loading && currentTab === "cssd" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Register steriliser / tray</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("cssd", async () => {
                    await createCssdMachine(machineForm);
                    setMachineForm({ code: "", name: "", machine_type: "autoclave" });
                  }, "Steriliser machine registered.");
                }}>
                  <div className="portal-form-grid">
                    <label>Machine code<TextInput required value={machineForm.code} onChange={(e) => setMachineForm({ ...machineForm, code: e.target.value })} placeholder="AUT-1" /></label>
                    <label>Name<TextInput required value={machineForm.name} onChange={(e) => setMachineForm({ ...machineForm, name: e.target.value })} placeholder="Steam Autoclave 1" /></label>
                  </div>
                  <label>Type<SelectInput value={machineForm.machine_type} onChange={(e) => setMachineForm({ ...machineForm, machine_type: e.target.value })}>
                    <option value="autoclave">Steam autoclave</option><option value="eto">EtO</option><option value="plasma">Plasma</option><option value="dry_heat">Dry heat</option>
                  </SelectInput></label>
                  <Button type="submit">Add steriliser</Button>
                </form>
                <hr />
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("cssd", async () => {
                    await createCssdTray(trayForm);
                    setTrayForm({ code: "", name: "", item_summary: "" });
                  }, "Instrument tray registered.");
                }}>
                  <div className="portal-form-grid">
                    <label>Tray code<TextInput required value={trayForm.code} onChange={(e) => setTrayForm({ ...trayForm, code: e.target.value })} placeholder="TR-GEN-01" /></label>
                    <label>Tray name<TextInput required value={trayForm.name} onChange={(e) => setTrayForm({ ...trayForm, name: e.target.value })} placeholder="Major Laparotomy" /></label>
                  </div>
                  <label>Instruments<TextInput value={trayForm.item_summary} onChange={(e) => setTrayForm({ ...trayForm, item_summary: e.target.value })} placeholder="Forceps, retractors…" /></label>
                  <Button type="submit" variant="secondary">Add tray</Button>
                </form>
              </Card>
              <Card>
                <h2>Start sterilisation cycle & issue sterile tray</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("cssd", async () => {
                    await startCssdCycle({
                      machine_id: cycleForm.machine_id,
                      tray_ids: [cycleForm.tray_id],
                      temperature_c: cycleForm.temperature_c || undefined,
                      pressure_kpa: cycleForm.pressure_kpa || undefined,
                    });
                  }, "Sterilisation cycle started.");
                }}>
                  <label>Machine<SelectInput required value={cycleForm.machine_id} onChange={(e) => setCycleForm({ ...cycleForm, machine_id: e.target.value })}>
                    <option value="">Select machine</option>
                    {machines.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}
                  </SelectInput></label>
                  <label>Dirty tray<SelectInput required value={cycleForm.tray_id} onChange={(e) => setCycleForm({ ...cycleForm, tray_id: e.target.value })}>
                    <option value="">Select dirty tray</option>
                    {trays.filter((t) => t.status === "dirty").map((t) => <option key={t.id} value={t.id}>{t.code} · {t.name}</option>)}
                  </SelectInput></label>
                  <div className="portal-form-grid">
                    <label>Temp (°C)<TextInput value={cycleForm.temperature_c} onChange={(e) => setCycleForm({ ...cycleForm, temperature_c: e.target.value })} /></label>
                    <label>Pressure (kPa)<TextInput value={cycleForm.pressure_kpa} onChange={(e) => setCycleForm({ ...cycleForm, pressure_kpa: e.target.value })} /></label>
                  </div>
                  <Button type="submit">Start load</Button>
                </form>
                <hr />
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("cssd", async () => {
                    await issueCssdTray(issueForm);
                    setIssueForm({ tray_id: "", destination_label: "", issued_to_name: "" });
                  }, "Sterile tray issued.");
                }}>
                  <label>Sterile tray<SelectInput required value={issueForm.tray_id} onChange={(e) => setIssueForm({ ...issueForm, tray_id: e.target.value })}>
                    <option value="">Select sterile tray</option>
                    {trays.filter((t) => t.status === "sterile").map((t) => <option key={t.id} value={t.id}>{t.code} · {t.name}</option>)}
                  </SelectInput></label>
                  <div className="portal-form-grid">
                    <label>Destination (OT / Ward)<TextInput required value={issueForm.destination_label} onChange={(e) => setIssueForm({ ...issueForm, destination_label: e.target.value })} placeholder="OT Theatre 1" /></label>
                    <label>Issued to<TextInput value={issueForm.issued_to_name} onChange={(e) => setIssueForm({ ...issueForm, issued_to_name: e.target.value })} placeholder="Staff name" /></label>
                  </div>
                  <Button type="submit" variant="secondary">Issue tray</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h2>Instrument trays & sterilisation loads</h2>
            <DataTable>
              <thead><tr><th>Code</th><th>Tray</th><th>Status</th><th>Passed load</th></tr></thead>
              <tbody>
                {trays.length ? trays.map((t) => (
                  <tr key={t.id}>
                    <td>{t.code}</td><td>{t.name}</td>
                    <td><Badge tone={badgeToneForStatus(t.status)}>{t.status}</Badge></td>
                    <td>{t.current_cycle_load || "—"}</td>
                  </tr>
                )) : <tr><td colSpan={4} className="empty">No instrument trays registered yet.</td></tr>}
              </tbody>
            </DataTable>
          </Card>

          <Card>
            <h2>Sterilisation cycles</h2>
            <DataTable>
              <thead><tr><th>Load #</th><th>Machine</th><th>BI / CI</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {cycles.length ? cycles.map((c) => (
                  <tr key={c.id}>
                    <td>{c.load_number}</td><td>{c.machine_code}</td>
                    <td>{c.bi_result} / {c.ci_result}</td>
                    <td><Badge tone={badgeToneForStatus(c.status)}>{c.status}</Badge></td>
                    <td>
                      {canWrite && c.status === "running" ? (
                        <div className="page-actions">
                          <Button type="button" onClick={() => void runAction("cssd", () => completeCssdCycle(c.id, { bi_result: "pass", ci_result: "pass" }).then(() => undefined), "Cycle passed; trays released.")}>Pass BI+CI</Button>
                          <Button type="button" variant="danger" onClick={() => void runAction("cssd", () => completeCssdCycle(c.id, { bi_result: "fail", ci_result: "fail" }).then(() => undefined), "Cycle marked failed; trays blocked.")}>Fail load</Button>
                        </div>
                      ) : "—"}
                    </td>
                  </tr>
                )) : <tr><td colSpan={5} className="empty">No sterilisation cycles recorded yet.</td></tr>}
              </tbody>
            </DataTable>
          </Card>

          <Card>
            <h2>Tray issues & traceability</h2>
            <DataTable>
              <thead><tr><th>Issue #</th><th>Tray</th><th>Load</th><th>Destination</th><th>Patient</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {issues.length ? issues.map((iss) => (
                  <tr key={iss.id}>
                    <td>{iss.issue_number}</td><td>{iss.tray_code}</td><td>{iss.load_number}</td>
                    <td>{iss.destination_label}</td><td>{iss.patient_uhid ? `${iss.patient_name} (${iss.patient_uhid})` : "—"}</td>
                    <td><Badge tone={badgeToneForStatus(iss.status)}>{iss.status}</Badge></td>
                    <td>
                      {canWrite && iss.status === "issued" ? (
                        <Button type="button" variant="secondary" onClick={() => void runAction("cssd", () => returnCssdTray(iss.id, { mark_decontaminated: true }).then(() => undefined), "Tray returned and decontaminated.")}>Return & decontaminate</Button>
                      ) : "—"}
                    </td>
                  </tr>
                )) : <tr><td colSpan={7} className="empty">No tray issues recorded yet.</td></tr>}
              </tbody>
            </DataTable>
          </Card>
        </div>
      )}

      {!loading && currentTab === "dietary" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Diet types</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("dietary", async () => {
                    await createDietType(dietTypeForm);
                    setDietTypeForm({ code: "", name: "", description: "", is_npo: false });
                  }, "Diet type saved.");
                }}>
                  <div className="portal-form-grid">
                    <label>Code<TextInput required value={dietTypeForm.code} onChange={(e) => setDietTypeForm({ ...dietTypeForm, code: e.target.value })} placeholder="DIAB" /></label>
                    <label>Name<TextInput required value={dietTypeForm.name} onChange={(e) => setDietTypeForm({ ...dietTypeForm, name: e.target.value })} placeholder="Diabetic" /></label>
                  </div>
                  <label className="checkbox-row"><input type="checkbox" checked={dietTypeForm.is_npo} onChange={(e) => setDietTypeForm({ ...dietTypeForm, is_npo: e.target.checked })} /> NPO (nil per oral)</label>
                  <Button type="submit">Save diet type</Button>
                </form>
              </Card>
              <Card>
                <h2>Place inpatient diet order</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("dietary", async () => {
                    await placeDietOrder(dietOrderForm);
                    setDietOrderForm({ admission_id: "", diet_type_id: "", allergies_note: "", meal_notes: "" });
                  }, "Diet order placed.");
                }}>
                  <label>Admission ID<TextInput required value={dietOrderForm.admission_id} onChange={(e) => setDietOrderForm({ ...dietOrderForm, admission_id: e.target.value })} placeholder="UUID of open admission" /></label>
                  <label>Diet type<SelectInput required value={dietOrderForm.diet_type_id} onChange={(e) => setDietOrderForm({ ...dietOrderForm, diet_type_id: e.target.value })}>
                    <option value="">Select diet type</option>
                    {dietTypes.map((d) => <option key={d.id} value={d.id}>{d.code} · {d.name}</option>)}
                  </SelectInput></label>
                  <div className="portal-form-grid">
                    <label>Allergies<TextInput value={dietOrderForm.allergies_note} onChange={(e) => setDietOrderForm({ ...dietOrderForm, allergies_note: e.target.value })} /></label>
                    <label>Meal notes<TextInput value={dietOrderForm.meal_notes} onChange={(e) => setDietOrderForm({ ...dietOrderForm, meal_notes: e.target.value })} /></label>
                  </div>
                  <Button type="submit">Order diet</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <div className="page-actions" style={{ justifyContent: "space-between", marginBottom: 12 }}>
              <h2>Kitchen meal list</h2>
              <SelectInput value={mealSlot} onChange={(e) => setMealSlot(e.target.value)} aria-label="Meal slot">
                <option value="breakfast">Breakfast</option><option value="lunch">Lunch</option><option value="dinner">Dinner</option><option value="snack">Snack</option>
              </SelectInput>
            </div>
            <DataTable>
              <thead><tr><th>Ward / Bed</th><th>Patient</th><th>Diet</th><th>Allergies / Notes</th><th>Delivery</th><th>Action</th></tr></thead>
              <tbody>
                {kitchenMeals.length ? kitchenMeals.map((row) => (
                  <tr key={`${row.diet_order_id}-${row.meal_slot}`}>
                    <td>{row.ward_name || "—"} {row.bed_code}</td>
                    <td>{row.patient_name} ({row.patient_uhid})</td>
                    <td>{row.diet_type_name}{row.is_npo ? " [NPO]" : ""}</td>
                    <td>{[row.allergies_note, row.meal_notes].filter(Boolean).join(" · ") || "—"}</td>
                    <td><Badge tone={badgeToneForStatus(row.delivery_status)}>{row.delivery_status}</Badge></td>
                    <td>
                      {canWrite && row.delivery_status === "pending" ? (
                        <Button type="button" onClick={() => void runAction("dietary", () => recordMealDelivery({ diet_order_id: row.diet_order_id, meal_slot: mealSlot, delivery_status: "delivered" }).then(() => undefined), "Meal delivery confirmed.")}>Confirm delivered</Button>
                      ) : "—"}
                    </td>
                  </tr>
                )) : <tr><td colSpan={6} className="empty">No active inpatient diet orders for this meal slot.</td></tr>}
              </tbody>
            </DataTable>
          </Card>

          <Card>
            <h2>Diet orders</h2>
            <DataTable>
              <thead><tr><th>Admission</th><th>Patient</th><th>Diet</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {dietOrders.length ? dietOrders.map((o) => (
                  <tr key={o.id}>
                    <td>{o.admission_number}</td><td>{o.patient_name} ({o.patient_uhid})</td><td>{o.diet_type_name}</td>
                    <td><Badge tone={badgeToneForStatus(o.status)}>{o.status}</Badge></td>
                    <td>{canWrite && o.status === "active" ? <Button type="button" variant="secondary" onClick={() => void runAction("dietary", () => stopDietOrder(o.id).then(() => undefined), "Diet order stopped.")}>Stop</Button> : "—"}</td>
                  </tr>
                )) : <tr><td colSpan={5} className="empty">No diet orders recorded.</td></tr>}
              </tbody>
            </DataTable>
          </Card>
        </div>
      )}

      {!loading && currentTab === "housekeeping" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>New cleaning task</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("housekeeping", async () => {
                    await createCleaningTask(taskForm);
                    setTaskForm({ area_name: "", priority: "routine", notes: "" });
                  }, "Cleaning task created.");
                }}>
                  <label>Area / room / bed<TextInput required value={taskForm.area_name} onChange={(e) => setTaskForm({ ...taskForm, area_name: e.target.value })} placeholder="ICU Corridor / Room 201" /></label>
                  <label>Priority<SelectInput value={taskForm.priority} onChange={(e) => setTaskForm({ ...taskForm, priority: e.target.value })}>
                    <option value="routine">Routine</option><option value="urgent">Urgent</option><option value="stat">STAT</option>
                  </SelectInput></label>
                  <Button type="submit">Create task</Button>
                </form>
              </Card>
              <Card>
                <h2>Send laundry batch</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("housekeeping", async () => {
                    await createLaundryBatch({ item_description: laundryForm.item_description, sent_count: Number(laundryForm.sent_count), notes: laundryForm.notes });
                    setLaundryForm({ item_description: "", sent_count: "10", notes: "" });
                  }, "Laundry batch sent.");
                }}>
                  <label>Linen description<TextInput required value={laundryForm.item_description} onChange={(e) => setLaundryForm({ ...laundryForm, item_description: e.target.value })} placeholder="Bed sheets & pillow covers" /></label>
                  <label>Sent count<TextInput required type="number" min={1} value={laundryForm.sent_count} onChange={(e) => setLaundryForm({ ...laundryForm, sent_count: e.target.value })} /></label>
                  <Button type="submit" variant="secondary">Dispatch laundry</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h2>Cleaning tasks</h2>
            <DataTable>
              <thead><tr><th>Task #</th><th>Area / Bed</th><th>Source</th><th>Priority</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {tasks.length ? tasks.map((t) => {
                  const next = nextHousekeepingStatus(t.status);
                  return (
                    <tr key={t.id}>
                      <td>{t.task_number}</td><td>{t.area_name}</td><td>{t.source}</td>
                      <td>{t.priority}</td><td><Badge tone={badgeToneForStatus(t.status)}>{t.status}</Badge></td>
                      <td>
                        {canWrite && next ? (
                          <Button type="button" onClick={() => void runAction("housekeeping", () => transitionCleaningTask(t.id, { status: next }).then(() => undefined), `Task marked ${next}.`)}>
                            Mark {next.replace("_", " ")}
                          </Button>
                        ) : "—"}
                      </td>
                    </tr>
                  );
                }) : <tr><td colSpan={6} className="empty">No cleaning tasks found.</td></tr>}
              </tbody>
            </DataTable>
          </Card>

          <Card>
            <h2>Laundry batches</h2>
            <DataTable>
              <thead><tr><th>Batch #</th><th>Items</th><th>Sent / Returned</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {batches.length ? batches.map((b) => (
                  <tr key={b.id}>
                    <td>{b.batch_number}</td><td>{b.item_description}</td><td>{b.sent_count} / {b.returned_count}</td>
                    <td><Badge tone={badgeToneForStatus(b.status)}>{b.status}</Badge></td>
                    <td>
                      {canWrite && b.status === "sent" && <Button type="button" variant="secondary" onClick={() => void runAction("housekeeping", () => transitionLaundryBatch(b.id, { status: "washed" }).then(() => undefined), "Marked washed.")}>Mark washed</Button>}
                      {canWrite && b.status === "washed" && <Button type="button" onClick={() => void runAction("housekeeping", () => transitionLaundryBatch(b.id, { status: "returned", returned_count: b.sent_count }).then(() => undefined), "Batch returned.")}>Mark returned</Button>}
                      {(!canWrite || b.status === "returned") && "—"}
                    </td>
                  </tr>
                )) : <tr><td colSpan={5} className="empty">No laundry batches recorded.</td></tr>}
              </tbody>
            </DataTable>
          </Card>
        </div>
      )}

      {!loading && currentTab === "ambulance" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Register ambulance</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("ambulance", async () => {
                    await createAmbulanceVehicle(vehicleForm);
                    setVehicleForm({ code: "", plate_number: "", vehicle_type: "bls" });
                  }, "Ambulance vehicle added.");
                }}>
                  <div className="portal-form-grid">
                    <label>Code<TextInput required value={vehicleForm.code} onChange={(e) => setVehicleForm({ ...vehicleForm, code: e.target.value })} placeholder="AMB-01" /></label>
                    <label>Plate number<TextInput required value={vehicleForm.plate_number} onChange={(e) => setVehicleForm({ ...vehicleForm, plate_number: e.target.value })} placeholder="BA-1-CHA-1001" /></label>
                  </div>
                  <label>Type<SelectInput value={vehicleForm.vehicle_type} onChange={(e) => setVehicleForm({ ...vehicleForm, vehicle_type: e.target.value })}>
                    <option value="bls">BLS</option><option value="als">ALS</option>
                  </SelectInput></label>
                  <Button type="submit">Save vehicle</Button>
                </form>
              </Card>
              <Card>
                <h2>Dispatch trip</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("ambulance", async () => {
                    await dispatchAmbulanceTrip({
                      vehicle_id: tripForm.vehicle_id,
                      pickup_location: tripForm.pickup_location,
                      drop_location: tripForm.drop_location,
                      start_odometer: Number(tripForm.start_odometer),
                      crew_notes: tripForm.crew_notes,
                    });
                    setTripForm({ vehicle_id: "", pickup_location: "", drop_location: "", start_odometer: "0", crew_notes: "" });
                  }, "Ambulance dispatched.");
                }}>
                  <label>Vehicle<SelectInput required value={tripForm.vehicle_id} onChange={(e) => setTripForm({ ...tripForm, vehicle_id: e.target.value })}>
                    <option value="">Select vehicle</option>
                    {vehicles.map((v) => <option key={v.id} value={v.id}>{v.code} · {v.plate_number} ({v.vehicle_type.toUpperCase()})</option>)}
                  </SelectInput></label>
                  <div className="portal-form-grid">
                    <label>Pickup<TextInput required value={tripForm.pickup_location} onChange={(e) => setTripForm({ ...tripForm, pickup_location: e.target.value })} /></label>
                    <label>Drop<TextInput required value={tripForm.drop_location} onChange={(e) => setTripForm({ ...tripForm, drop_location: e.target.value })} /></label>
                  </div>
                  <label>Start odometer<TextInput required type="number" min={0} value={tripForm.start_odometer} onChange={(e) => setTripForm({ ...tripForm, start_odometer: e.target.value })} /></label>
                  <Button type="submit">Dispatch trip</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h2>Ambulance trips</h2>
            <DataTable>
              <thead><tr><th>Trip #</th><th>Vehicle</th><th>Route</th><th>Odometer</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {trips.length ? trips.map((tr) => (
                  <tr key={tr.id}>
                    <td>{tr.trip_number}</td><td>{tr.vehicle_code} ({tr.plate_number})</td>
                    <td>{tr.pickup_location} → {tr.drop_location}</td>
                    <td>{tr.start_odometer} → {tr.end_odometer ?? "…"}</td>
                    <td><Badge tone={badgeToneForStatus(tr.status)}>{tr.status}</Badge></td>
                    <td>
                      {canWrite && ["dispatched", "en_route"].includes(tr.status) ? (
                        <div className="page-actions">
                          {tr.status === "dispatched" && <Button type="button" variant="secondary" onClick={() => void runAction("ambulance", () => actOnAmbulanceTrip(tr.id, { action: "en_route" }).then(() => undefined), "Trip marked en route.")}>En route</Button>}
                          <TextInput type="number" min={tr.start_odometer} placeholder="End odo" value={endOdometers[tr.id] ?? String(tr.start_odometer)} onChange={(e) => setEndOdometers({ ...endOdometers, [tr.id]: e.target.value })} style={{ width: 95 }} />
                          <Button type="button" onClick={() => void runAction("ambulance", () => actOnAmbulanceTrip(tr.id, { action: "complete", end_odometer: Number(endOdometers[tr.id] ?? tr.start_odometer) }).then(() => undefined), "Trip completed.")}>Complete</Button>
                        </div>
                      ) : "—"}
                    </td>
                  </tr>
                )) : <tr><td colSpan={6} className="empty">No ambulance trips recorded.</td></tr>}
              </tbody>
            </DataTable>
          </Card>
        </div>
      )}

      {!loading && currentTab === "biomedical" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Register equipment asset</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("biomedical", async () => {
                    await createBiomedicalAsset({ ...assetForm, calibration_due_date: assetForm.calibration_due_date || null });
                    setAssetForm({ asset_tag: "", name: "", serial_number: "", vendor_name: "", calibration_due_date: "" });
                  }, "Equipment asset registered.");
                }}>
                  <div className="portal-form-grid">
                    <label>Asset tag<TextInput required value={assetForm.asset_tag} onChange={(e) => setAssetForm({ ...assetForm, asset_tag: e.target.value })} placeholder="BIO-001" /></label>
                    <label>Name<TextInput required value={assetForm.name} onChange={(e) => setAssetForm({ ...assetForm, name: e.target.value })} placeholder="ICU Ventilator" /></label>
                  </div>
                  <div className="portal-form-grid">
                    <label>Serial #<TextInput value={assetForm.serial_number} onChange={(e) => setAssetForm({ ...assetForm, serial_number: e.target.value })} /></label>
                    <label>Calibration due<TextInput type="date" value={assetForm.calibration_due_date} onChange={(e) => setAssetForm({ ...assetForm, calibration_due_date: e.target.value })} /></label>
                  </div>
                  <Button type="submit">Add asset</Button>
                </form>
              </Card>
              <Card>
                <h2>Schedule PM / report breakdown</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("biomedical", async () => {
                    await createBiomedicalSchedule({ asset_id: pmForm.asset_id, title: pmForm.title, interval_days: Number(pmForm.interval_days), next_due_on: pmForm.next_due_on });
                    setPmForm({ asset_id: "", title: "", interval_days: "90", next_due_on: "" });
                  }, "PM schedule saved.");
                }}>
                  <label>Asset<SelectInput required value={pmForm.asset_id} onChange={(e) => setPmForm({ ...pmForm, asset_id: e.target.value })}>
                    <option value="">Select asset</option>
                    {assets.map((a) => <option key={a.id} value={a.id}>{a.asset_tag} · {a.name}</option>)}
                  </SelectInput></label>
                  <div className="portal-form-grid">
                    <label>PM title<TextInput required value={pmForm.title} onChange={(e) => setPmForm({ ...pmForm, title: e.target.value })} placeholder="Calibration" /></label>
                    <label>Next due<TextInput required type="date" value={pmForm.next_due_on} onChange={(e) => setPmForm({ ...pmForm, next_due_on: e.target.value })} /></label>
                  </div>
                  <Button type="submit" variant="secondary">Schedule PM</Button>
                </form>
                <hr />
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("biomedical", async () => {
                    await openBreakdownTicket(ticketForm);
                    setTicketForm({ asset_id: "", reported_issue: "", priority: "medium" });
                  }, "Breakdown ticket opened.");
                }}>
                  <label>Asset<SelectInput required value={ticketForm.asset_id} onChange={(e) => setTicketForm({ ...ticketForm, asset_id: e.target.value })}>
                    <option value="">Select asset</option>
                    {assets.map((a) => <option key={a.id} value={a.id}>{a.asset_tag} · {a.name}</option>)}
                  </SelectInput></label>
                  <label>Reported issue<TextInput required value={ticketForm.reported_issue} onChange={(e) => setTicketForm({ ...ticketForm, reported_issue: e.target.value })} /></label>
                  <Button type="submit">Open breakdown</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h2>Equipment & PM schedules</h2>
            <DataTable>
              <thead><tr><th>Tag</th><th>Asset</th><th>Calibration due</th><th>Status</th></tr></thead>
              <tbody>
                {assets.length ? assets.map((a) => (
                  <tr key={a.id}><td>{a.asset_tag}</td><td>{a.name}</td><td>{a.calibration_due_date ?? "—"}</td><td><Badge tone={badgeToneForStatus(a.status)}>{a.status}</Badge></td></tr>
                )) : <tr><td colSpan={4} className="empty">No biomedical assets registered.</td></tr>}
              </tbody>
            </DataTable>
            {schedules.length > 0 && (
              <DataTable>
                <thead><tr><th>Asset</th><th>PM Task</th><th>Interval</th><th>Next due</th><th>Action</th></tr></thead>
                <tbody>
                  {schedules.map((pm) => (
                    <tr key={pm.id}>
                      <td>{pm.asset_tag}</td><td>{pm.title}</td><td>{pm.interval_days}d</td><td>{pm.next_due_on}</td>
                      <td>{canWrite ? <Button type="button" variant="secondary" onClick={() => void runAction("biomedical", () => completeBiomedicalSchedule(pm.id).then(() => undefined), "PM completed.")}>Complete PM</Button> : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
          </Card>

          <Card>
            <h2>Breakdown tickets</h2>
            <DataTable>
              <thead><tr><th>Ticket #</th><th>Asset</th><th>Issue</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {tickets.length ? tickets.map((t) => (
                  <tr key={t.id}>
                    <td>{t.ticket_number}</td><td>{t.asset_tag} · {t.asset_name}</td><td>{t.reported_issue}</td>
                    <td><Badge tone={badgeToneForStatus(t.status)}>{t.status}</Badge></td>
                    <td>
                      {canWrite && t.status !== "resolved" ? (
                        <div className="page-actions">
                          {t.status === "open" && <Button type="button" variant="secondary" onClick={() => void runAction("biomedical", () => actOnBreakdownTicket(t.id, { action: "assign" }).then(() => undefined), "Ticket assigned.")}>Assign me</Button>}
                          <TextInput placeholder="Resolution note" value={resolutionNotes[t.id] ?? ""} onChange={(e) => setResolutionNotes({ ...resolutionNotes, [t.id]: e.target.value })} style={{ width: 160 }} />
                          <Button type="button" onClick={() => void runAction("biomedical", () => actOnBreakdownTicket(t.id, { action: "resolve", resolution_notes: resolutionNotes[t.id] || "Fixed" }).then(() => undefined), "Ticket resolved.")}>Resolve</Button>
                        </div>
                      ) : (t.resolution_notes || "—")}
                    </td>
                  </tr>
                )) : <tr><td colSpan={5} className="empty">No breakdown tickets reported.</td></tr>}
              </tbody>
            </DataTable>
          </Card>
        </div>
      )}

      {!loading && currentTab === "mrd" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Record folder & ICD coding</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("mrd", async () => {
                    await createMrdFolder(folderForm);
                    setFolderForm({ patient_id: "", current_location: "" });
                  }, "Record folder created.");
                }}>
                  <div className="portal-form-grid">
                    <label>Patient ID<TextInput required value={folderForm.patient_id} onChange={(e) => setFolderForm({ ...folderForm, patient_id: e.target.value })} placeholder="Patient UUID" /></label>
                    <label>Shelf location<TextInput required value={folderForm.current_location} onChange={(e) => setFolderForm({ ...folderForm, current_location: e.target.value })} placeholder="Rack A-01" /></label>
                  </div>
                  <Button type="submit">Create folder</Button>
                </form>
                <hr />
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("mrd", async () => {
                    await saveCodingReview({
                      encounter_id: Number(reviewForm.encounter_id),
                      icd_codes: [{ code: reviewForm.icd_code, description: reviewForm.icd_desc }],
                      sign_off: reviewForm.sign_off,
                    });
                    setReviewForm({ encounter_id: "", icd_code: "", icd_desc: "", sign_off: true });
                  }, "Coding review saved.");
                }}>
                  <div className="portal-form-grid">
                    <label>Closed encounter ID<TextInput required type="number" min={1} value={reviewForm.encounter_id} onChange={(e) => setReviewForm({ ...reviewForm, encounter_id: e.target.value })} /></label>
                    <label>ICD-10 code<TextInput required value={reviewForm.icd_code} onChange={(e) => setReviewForm({ ...reviewForm, icd_code: e.target.value })} placeholder="J18.9" /></label>
                  </div>
                  <label>Description<TextInput value={reviewForm.icd_desc} onChange={(e) => setReviewForm({ ...reviewForm, icd_desc: e.target.value })} /></label>
                  <Button type="submit" variant="secondary">Save & sign off coding</Button>
                </form>
              </Card>
              <Card>
                <h2>Birth & Death statutory registers</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("mrd", async () => {
                    await createBirthRegister({
                      newborn_name: birthForm.newborn_name,
                      sex: birthForm.sex,
                      birth_datetime: birthForm.birth_datetime,
                      weight_grams: birthForm.weight_grams ? Number(birthForm.weight_grams) : null,
                      delivery_type: birthForm.delivery_type,
                    });
                    setBirthForm({ newborn_name: "", sex: "F", birth_datetime: "", weight_grams: "3000", delivery_type: "" });
                  }, "Birth register entry appended.");
                }}>
                  <div className="portal-form-grid">
                    <label>Newborn name<TextInput value={birthForm.newborn_name} onChange={(e) => setBirthForm({ ...birthForm, newborn_name: e.target.value })} /></label>
                    <label>Sex<SelectInput value={birthForm.sex} onChange={(e) => setBirthForm({ ...birthForm, sex: e.target.value })}><option value="F">F</option><option value="M">M</option></SelectInput></label>
                  </div>
                  <div className="portal-form-grid">
                    <label>Birth date & time<TextInput required type="datetime-local" value={birthForm.birth_datetime} onChange={(e) => setBirthForm({ ...birthForm, birth_datetime: e.target.value })} /></label>
                    <label>Weight (g)<TextInput type="number" min={100} value={birthForm.weight_grams} onChange={(e) => setBirthForm({ ...birthForm, weight_grams: e.target.value })} /></label>
                  </div>
                  <Button type="submit">Record birth</Button>
                </form>
                <hr />
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("mrd", async () => {
                    await createDeathRegister(deathForm);
                    setDeathForm({ deceased_name: "", sex: "M", death_datetime: "", cause_of_death: "" });
                  }, "Death register entry appended.");
                }}>
                  <div className="portal-form-grid">
                    <label>Deceased name<TextInput required value={deathForm.deceased_name} onChange={(e) => setDeathForm({ ...deathForm, deceased_name: e.target.value })} /></label>
                    <label>Death date & time<TextInput required type="datetime-local" value={deathForm.death_datetime} onChange={(e) => setDeathForm({ ...deathForm, death_datetime: e.target.value })} /></label>
                  </div>
                  <label>Cause of death<TextInput required value={deathForm.cause_of_death} onChange={(e) => setDeathForm({ ...deathForm, cause_of_death: e.target.value })} /></label>
                  <Button type="submit" variant="secondary">Record death</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h2>MRD folders</h2>
            <DataTable>
              <thead><tr><th>Folder #</th><th>Patient</th><th>Location</th><th>Status</th><th>Due back</th><th>Action</th></tr></thead>
              <tbody>
                {folders.length ? folders.map((f) => (
                  <tr key={f.id}>
                    <td>{f.folder_number}</td><td>{f.patient_name} ({f.patient_uhid})</td><td>{f.current_location}</td>
                    <td><Badge tone={f.is_overdue ? "warning" : badgeToneForStatus(f.status)}>{f.is_overdue ? "overdue" : f.status}</Badge></td>
                    <td>{f.due_back_at ? formatHospitalDateTime(f.due_back_at) : "—"}</td>
                    <td>
                      {canWrite && f.status === "in_mrd" && (
                        <div className="page-actions">
                          <TextInput type="datetime-local" value={borrowDue[f.id] ?? ""} onChange={(e) => setBorrowDue({ ...borrowDue, [f.id]: e.target.value })} />
                          <Button type="button" onClick={() => void runAction("mrd", () => borrowMrdFolder(f.id, { due_back_at: borrowDue[f.id] }).then(() => undefined), "Folder checked out.")}>Borrow</Button>
                        </div>
                      )}
                      {canWrite && f.status === "borrowed" && <Button type="button" variant="secondary" onClick={() => void runAction("mrd", () => returnMrdFolder(f.id, {}).then(() => undefined), "Folder returned to MRD.")}>Return</Button>}
                      {!canWrite && "—"}
                    </td>
                  </tr>
                )) : <tr><td colSpan={6} className="empty">No MRD folders registered.</td></tr>}
              </tbody>
            </DataTable>
          </Card>

          <div className="portal-form-grid">
            <Card>
              <h2>ICD coding reviews ({reviews.length})</h2>
              <DataTable>
                <thead><tr><th>Encounter</th><th>Patient</th><th>ICD codes</th><th>Status</th></tr></thead>
                <tbody>
                  {reviews.length ? reviews.map((r) => (
                    <tr key={r.id}><td>{r.encounter_number}</td><td>{r.patient_name}</td><td>{r.icd_codes.map((c) => c.code).join(", ") || "—"}</td><td><Badge tone={badgeToneForStatus(r.status)}>{r.status}</Badge></td></tr>
                  )) : <tr><td colSpan={4} className="empty">No coding reviews yet.</td></tr>}
                </tbody>
              </DataTable>
            </Card>
            <Card>
              <h2>Birth ({births.length}) & Death ({deaths.length}) registers</h2>
              <DataTable>
                <thead><tr><th>Register #</th><th>Type</th><th>Name</th><th>Recorded at</th></tr></thead>
                <tbody>
                  {[
                    ...births.map((b) => ({ id: b.id, num: b.register_number, type: "Birth", name: b.newborn_name || b.mother_name || "Newborn", at: b.birth_datetime })),
                    ...deaths.map((d) => ({ id: d.id, num: d.register_number, type: "Death", name: d.deceased_name, at: d.death_datetime })),
                  ].map((row) => (
                    <tr key={row.id}><td>{row.num}</td><td>{row.type}</td><td>{row.name}</td><td>{formatHospitalDateTime(row.at)}</td></tr>
                  ))}
                  {!births.length && !deaths.length && <tr><td colSpan={4} className="empty">No statutory register entries yet.</td></tr>}
                </tbody>
              </DataTable>
            </Card>
          </div>
        </div>
      )}

      {!loading && currentTab === "feedback" && (
        <div className="page-stack">
          {canWrite && (
            <div className="portal-form-grid">
              <Card>
                <h2>Log feedback / grievance</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("feedback", async () => {
                    await createFeedbackEntry(feedbackForm);
                    setFeedbackForm({ entry_type: "complaint", category: "", summary: "", submitter_name: "", details: "" });
                  }, "Feedback entry logged.");
                }}>
                  <div className="portal-form-grid">
                    <label>Type<SelectInput value={feedbackForm.entry_type} onChange={(e) => setFeedbackForm({ ...feedbackForm, entry_type: e.target.value })}>
                      <option value="praise">Praise</option><option value="complaint">Complaint</option><option value="grievance">Grievance</option>
                    </SelectInput></label>
                    <label>Category<TextInput required value={feedbackForm.category} onChange={(e) => setFeedbackForm({ ...feedbackForm, category: e.target.value })} placeholder="Wait time / Billing" /></label>
                  </div>
                  <label>Summary<TextInput required value={feedbackForm.summary} onChange={(e) => setFeedbackForm({ ...feedbackForm, summary: e.target.value })} /></label>
                  <label>Submitter<TextInput value={feedbackForm.submitter_name} onChange={(e) => setFeedbackForm({ ...feedbackForm, submitter_name: e.target.value })} /></label>
                  <Button type="submit">Log entry</Button>
                </form>
              </Card>
              <Card>
                <h2>Facility SLA targets (hours)</h2>
                <form className="form" onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void runAction("feedback", () => saveFeedbackConfig(feedbackCfg).then(() => undefined), "SLA configuration saved.");
                }}>
                  <div className="portal-form-grid">
                    <label>Praise SLA<TextInput type="number" min={1} value={feedbackCfg.praise_sla_hours ?? ""} onChange={(e) => setFeedbackCfg({ ...feedbackCfg, praise_sla_hours: e.target.value ? Number(e.target.value) : null })} /></label>
                    <label>Complaint SLA<TextInput type="number" min={1} value={feedbackCfg.complaint_sla_hours ?? ""} onChange={(e) => setFeedbackCfg({ ...feedbackCfg, complaint_sla_hours: e.target.value ? Number(e.target.value) : null })} /></label>
                  </div>
                  <label>Grievance SLA<TextInput type="number" min={1} value={feedbackCfg.grievance_sla_hours ?? ""} onChange={(e) => setFeedbackCfg({ ...feedbackCfg, grievance_sla_hours: e.target.value ? Number(e.target.value) : null })} /></label>
                  <Button type="submit" variant="secondary">Save SLA targets</Button>
                </form>
              </Card>
            </div>
          )}

          <Card>
            <h2>Feedback & grievances</h2>
            <DataTable>
              <thead><tr><th>Entry #</th><th>Type</th><th>Category</th><th>Summary</th><th>SLA</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {feedbackEntries.length ? feedbackEntries.map((entry) => (
                  <tr key={entry.id}>
                    <td>{entry.entry_number}</td><td>{entry.entry_type}</td><td>{entry.category}</td><td>{entry.summary}</td>
                    <td>{entry.is_sla_breached ? <Badge tone="warning">SLA breached</Badge> : (entry.sla_target_hours ? `${entry.sla_target_hours}h` : "—")}</td>
                    <td><Badge tone={badgeToneForStatus(entry.status)}>{entry.status}</Badge></td>
                    <td>
                      {canWrite && entry.status !== "resolved" ? (
                        <div className="page-actions">
                          {entry.status === "open" && <Button type="button" variant="secondary" onClick={() => void runAction("feedback", () => updateFeedbackEntry(entry.id, { status: "in_review" }).then(() => undefined), "Moved to review.")}>Review</Button>}
                          {entry.status !== "escalated" && <Button type="button" variant="danger" onClick={() => void runAction("feedback", () => updateFeedbackEntry(entry.id, { status: "escalated" }).then(() => undefined), "Escalated.")}>Escalate</Button>}
                          <TextInput placeholder="Resolution response" value={feedbackResponses[entry.id] ?? ""} onChange={(e) => setFeedbackResponses({ ...feedbackResponses, [entry.id]: e.target.value })} style={{ width: 150 }} />
                          <Button type="button" onClick={() => void runAction("feedback", () => updateFeedbackEntry(entry.id, { status: "resolved", response_note: feedbackResponses[entry.id] || "Resolved" }).then(() => undefined), "Feedback resolved.")}>Resolve</Button>
                        </div>
                      ) : (entry.response_note || "—")}
                    </td>
                  </tr>
                )) : <tr><td colSpan={7} className="empty">No feedback entries recorded.</td></tr>}
              </tbody>
            </DataTable>
          </Card>
        </div>
      )}
    </div>
  );
}
