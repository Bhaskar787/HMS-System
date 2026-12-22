import type { Me } from "./api";

type FacilitySwitchOptions = {
  requestedFacility: string;
  currentFacility: string;
  currentUser: Me | null;
  isCurrent?: () => boolean;
  revalidatePrevious?: boolean;
  onRestoreFailed?: () => void;
  fetchProfile: () => Promise<Me>;
  persistFacility: (facility: string) => void;
  setFacility: (facility: string) => void;
  setUser: (user: Me | null) => void;
  setStatus: (status: "loading" | "authenticated" | "anonymous") => void;
};

/** Change the API facility context only when the server confirms that context. */
export async function switchFacilityContext({
  requestedFacility,
  currentFacility,
  currentUser,
  isCurrent = () => true,
  revalidatePrevious = false,
  onRestoreFailed,
  fetchProfile,
  persistFacility,
  setFacility,
  setUser,
  setStatus,
}: FacilitySwitchOptions): Promise<void> {
  if (!currentUser?.is_superuser) throw new Error("Only a system administrator can switch facility context.");
  const nextFacility = requestedFacility.trim().toUpperCase();
  if (!nextFacility) throw new Error("Select a facility first.");
  if (nextFacility === currentFacility.toUpperCase()) return;

  const previousFacility = currentFacility;
  setStatus("loading");
  setUser(null);
  persistFacility(nextFacility);
  setFacility(nextFacility);
  try {
    const profile = await fetchProfile();
    if (!isCurrent()) throw new Error("Your session has changed.");
    if (profile.facility?.toUpperCase() !== nextFacility) {
      throw new Error("The server did not authorize that facility context.");
    }
    setUser(profile);
    setStatus("authenticated");
  } catch (error) {
    if (!isCurrent()) throw error;
    persistFacility(previousFacility);
    setFacility(previousFacility);
    if (revalidatePrevious) {
      try {
        const restored = await fetchProfile();
        if (!isCurrent()) throw error;
        if (restored.facility?.toUpperCase() !== previousFacility.toUpperCase()) throw error;
        setUser(restored);
        setStatus("authenticated");
      } catch {
        if (isCurrent()) onRestoreFailed?.();
      }
    } else {
      setUser(currentUser);
      setStatus("authenticated");
    }
    throw error;
  }
}
