import {
  Activity, BadgeCheck, BedDouble, BriefcaseBusiness, Building2, CalendarDays, ChartColumn, Clock, Droplets, FileCheck,
  FlaskConical, HeartPulse, House, IdCard, KeyRound, Landmark, LockKeyhole, Microscope, Monitor, Package, Phone, Pill,
  Receipt, ScanLine, Scissors, ShieldCheck, Siren, Stethoscope, Ticket, ToggleRight, UserPlus, Users, Wallet, Workflow, Wrench,
  type LucideIcon,
} from "lucide-react";
import { routes } from "./routePaths";

/** One distinct icon for each destination, so the menu can be scanned by shape. */
const ICONS: Record<string, LucideIcon> = {
  [routes.home]: House, [routes.access]: ShieldCheck,
  [routes.myQueue]: Stethoscope, [routes.patientRegister]: UserPlus, [routes.patientAccess]: LockKeyhole,
  [routes.patientDirectory]: Users, [routes.appointments]: CalendarDays, [routes.walkIn]: Ticket, [routes.callCentre]: Phone,
  [routes.emergency]: Siren, [routes.inpatients]: BedDouble, [routes.nursing]: HeartPulse, [routes.theatre]: Scissors, [routes.icu]: Activity,
  [routes.billing]: Receipt, [routes.cashier]: Wallet, [routes.claims]: FileCheck, [routes.finance]: Landmark,
  [routes.pharmacy]: Pill, [routes.narcotics]: LockKeyhole, [routes.stores]: Package,
  "/laboratory": FlaskConical, [routes.microbiology]: Microscope, [routes.radiology]: ScanLine, [routes.bloodBank]: Droplets,
  [routes.reports]: ChartColumn, [routes.support]: Wrench,
  [routes.myClinicSessions]: Clock, [routes.myClinicalSetup]: BadgeCheck,
  [routes.modules]: ToggleRight, [routes.matrix]: KeyRound, [routes.staff]: IdCard, [routes.doctors]: Stethoscope,
  [routes.boards]: Monitor, [routes.hr]: BriefcaseBusiness,
  [routes.platform]: Workflow, [routes.facilities]: Building2,
};

export default function NavIcon({ to, size = 18 }: { to: string; size?: number }) {
  const Icon = ICONS[to] ?? Package;
  return <Icon size={size} strokeWidth={1.75} aria-hidden="true" />;
}
