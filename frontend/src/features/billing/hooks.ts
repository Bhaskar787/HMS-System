import { useState } from "react";
import { ApiError } from "../../shared/api/session";
import { useSave } from "../ipd/hooks";

/** Save something that moves money once. The same request keeps its key until it succeeds, so a second click or a
 * retry after a lost answer cannot pay twice. A conflict means the screen is out of date: `onConflict` reloads it. */
export function useMoneySave(onConflict?: () => void) {
  const { busy, save, error } = useSave();
  const [key, setKey] = useState(() => crypto.randomUUID());
  async function saveMoney(task: (key: string) => Promise<unknown>): Promise<boolean> {
    let conflict = false;
    const done = await save(async () => {
      try { await task(key); }
      catch (reason) { conflict = reason instanceof ApiError && reason.status === 409; throw reason; }
    });
    if (done || conflict) setKey(crypto.randomUUID());
    if (conflict) onConflict?.();
    return done;
  }
  return { busy, save: saveMoney, error };
}
