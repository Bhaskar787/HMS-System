import type { LucideIcon } from "lucide-react";
import { Menu } from "lucide-react";
import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import NavIcon from "./NavIcon";
import type { NavigationItem } from "./workspaceAccess";

export type PhoneTab = { to: string; label: string; end?: boolean; icon?: LucideIcon };

/** The bar at the bottom of phone screens: the few pages someone uses most, within reach of the thumb. */
export function PhoneTabBar({ tabs, children }: { tabs: PhoneTab[]; children: ReactNode }) {
  return <nav className="phone-tabs" aria-label="Main pages">
    {tabs.map(({ to, label, end, icon: Icon }) => <NavLink key={to} to={to} end={end} className="phone-tab">
      {Icon ? <Icon size={22} strokeWidth={1.75} aria-hidden="true" /> : <NavIcon to={to} size={22} />}<span>{label}</span></NavLink>)}
    {children}
  </nav>;
}

export default function StaffTabBar({ items, menuOpen, onMenu }: { items: NavigationItem[]; menuOpen: boolean; onMenu: () => void }) {
  return <PhoneTabBar tabs={items.map(({ to, label, end }) => ({ to, label, end }))}>
    <button type="button" className="phone-tab" aria-expanded={menuOpen} onClick={onMenu}><Menu size={22} strokeWidth={1.75} aria-hidden="true" /><span>Menu</span></button>
  </PhoneTabBar>;
}
