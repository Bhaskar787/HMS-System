import { useCallback, useRef, useState } from "react";
import {
  assignRole,
  fetchAssignments,
  fetchDepartments,
  fetchMatrix,
  fetchModules,
  fetchPermissionCodes,
  fetchRoles,
  fetchStaff,
  revokeRole,
  saveRolePermissions,
  toggleModule,
  type DepartmentChoice,
  type ModuleFlag,
  type RoleAssignment,
  type RoleName,
  type RoleRow,
  type StaffChoice,
} from "./api";
import type { Me } from "../auth/api";
import type { FormEvent } from "react";

type UseAdministrationOptions = {
  onError: (message: string | null) => void;
  onNotice: (message: string | null) => void;
  onAccessChanged?: () => Promise<unknown>;
};

export function useAdministration({ onError, onNotice, onAccessChanged }: UseAdministrationOptions) {
  const [modules, setModules] = useState<ModuleFlag[]>([]);
  const [matrix, setMatrix] = useState<RoleRow[] | null>(null);
  const [staff, setStaff] = useState<StaffChoice[]>([]);
  const [departments, setDepartments] = useState<DepartmentChoice[]>([]);
  const [assignments, setAssignments] = useState<RoleAssignment[]>([]);
  const [roles, setRoles] = useState<RoleName[]>([]);
  const [permissionCodes, setPermissionCodes] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [savingPermissions, setSavingPermissions] = useState(false);
  const [assigning, setAssigning] = useState(false);
  const [selectedRole, setSelectedRole] = useState("");
  const selectedRoleRef = useRef("");
  const [editedPermissions, setEditedPermissions] = useState<string[]>([]);
  const [staffCode, setStaffCode] = useState("");
  const [assignmentRole, setAssignmentRole] = useState("");
  const [assignmentDepartment, setAssignmentDepartment] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");

  const load = useCallback(async (profile: Me) => {
    setLoading(true);
    setLoadError(null);
    try {
      setModules(profile.modules.length ? profile.modules : await fetchModules());
      if (!profile.permissions.includes("admin.read")) {
        setMatrix(null);
        return;
      }
      const [rows, staffRows, departmentRows, assignmentRows, roleRows, codes] = await Promise.all([
        fetchMatrix(), fetchStaff(), fetchDepartments(), fetchAssignments(), fetchRoles(), fetchPermissionCodes(),
      ]);
      setMatrix(rows);
      setStaff(staffRows);
      setDepartments(departmentRows);
      setAssignments(assignmentRows);
      setRoles(roleRows);
      setPermissionCodes(codes);
      const firstRole = roleRows[0]?.name ?? "";
      const roleToEdit = roleRows.find((role) => role.name === selectedRoleRef.current)?.name ?? firstRole;
      setSelectedRole(roleToEdit);
      selectedRoleRef.current = roleToEdit;
      setAssignmentRole((current) => current || firstRole);
      setEditedPermissions(rows.find((row) => row.role === roleToEdit)?.permissions ?? []);
    } catch (reason) {
      setMatrix(null);
      setLoadError(reason instanceof Error ? reason.message : "Could not load role and access data.");
    } finally {
      setLoading(false);
    }
  }, []);

  function onRoleSelect(role: string) {
    setSelectedRole(role);
    selectedRoleRef.current = role;
    setEditedPermissions(matrix?.find((row) => row.role === role)?.permissions ?? []);
  }

  function toggleRolePermission(code: string, enabled: boolean) {
    const [module, action] = code.split(".");
    setEditedPermissions((current) => {
      const next = new Set(current);
      if (enabled) {
        next.add(code);
        if (action !== "read") next.add(`${module}.read`);
      } else {
        next.delete(code);
        if (action === "read") {
          next.delete(`${module}.write`);
          next.delete(`${module}.approve`);
          next.delete(`${module}.manage_own_setup`);
        }
      }
      return [...next].sort();
    });
  }

  async function onSaveRolePermissions() {
    onError(null); setSavingPermissions(true);
    try {
      await saveRolePermissions(selectedRole, editedPermissions);
      setMatrix(await fetchMatrix());
      await onAccessChanged?.();
      onNotice(`Permissions saved for ${selectedRole}.`);
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "Could not save role permissions");
    } finally { setSavingPermissions(false); }
  }

  async function onAssign(event: FormEvent) {
    event.preventDefault();
    if (assigning) return;
    onError(null);
    setAssigning(true);
    try {
      await assignRole({
        staff_code: staffCode,
        role: assignmentRole,
        ...(assignmentDepartment ? { department: assignmentDepartment } : {}),
        ...(validFrom ? { valid_from: validFrom } : {}),
        valid_to: validTo || null,
      });
      setAssignments(await fetchAssignments());
      await onAccessChanged?.();
      onNotice(`Assigned ${assignmentRole} to ${staff.find((row) => row.staff_code === staffCode)?.full_name ?? staffCode}.`);
      setStaffCode(""); setAssignmentDepartment(""); setValidFrom(""); setValidTo("");
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "Could not assign role");
    } finally { setAssigning(false); }
  }

  async function onRevoke(assignment: RoleAssignment) {
    onError(null);
    try {
      await revokeRole(assignment.id);
      setAssignments(await fetchAssignments());
      await onAccessChanged?.();
      onNotice(`Revoked ${assignment.role} from ${assignment.staff_name}.`);
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "Could not revoke role");
    }
  }

  return {
    modules, setModules, matrix, setMatrix, staff, departments, assignments, setAssignments, roles, permissionCodes,
    loading, loadError, savingPermissions, assigning,
    selectedRole, editedPermissions, staffCode, setStaffCode, assignmentRole, setAssignmentRole,
    assignmentDepartment, setAssignmentDepartment, validFrom, setValidFrom, validTo, setValidTo,
    load, onRoleSelect, toggleRolePermission, onSaveRolePermissions, onAssign, onRevoke,
    refreshAccess: onAccessChanged,
  };
}

export { toggleModule };
