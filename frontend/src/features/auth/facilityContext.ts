import type { Me } from "./api";

type FacilitySwitchOptions = {
  requestedFacility: string;
  currentFacility: string;
  currentUser: Me | null;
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
    if (profile.facility?.toUpperCase() !== nextFacility) {
      throw new Error("The server did not authorize that facility context.");
    }
    setUser(profile);
    setStatus("authenticated");
  } catch (error) {
    persistFacility(previousFacility);
    setFacility(previousFacility);
    setUser(currentUser);
    setStatus("authenticated");
    throw error;
  }
}
