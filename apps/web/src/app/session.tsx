import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, createContext, useContext, useState } from "react";
import { DEMO, api, setCsrf } from "../api/client";
import { ApiError } from "../api/errors";
import type { Feature, Me, Page, Role, Unit } from "../api/types";
import { useToast } from "../components/ui";

export function useMe() {
  return useQuery({
    queryKey: ["me"], staleTime: Infinity, retry: false,
    queryFn: async () => {
      try { const me = await api.get<Me>("/auth/me"); setCsrf(me.csrf_token); return me; } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
  });
}

interface Session { me: Me; unitId: string | null; setUnitId: (id: string) => void; units: { id: string; name: string }[]; facilityId: string | null; is: (r: Role) => boolean }
const Ctx = createContext<Session>(null!);
export const useSession = () => useContext(Ctx);

export function SessionProvider({ me, children }: { me: Me; children: ReactNode }) {
  const own = me.memberships.flatMap((m) => (m.unit ? [m.unit] : []));
  const wide = me.memberships.some((m) => !m.unit);      // role yang berlaku untuk seluruh fasilitas
  const all = useQuery({ queryKey: ["units"], enabled: wide, queryFn: () => api.get<Page<Unit>>("/units") });
  const units = wide ? all.data?.items ?? [] : own.filter((u, i) => own.findIndex((x) => x.id === u.id) === i);
  const [picked, setUnitId] = useState<string | null>(null);
  return (
    <Ctx.Provider value={{ me, units, setUnitId, unitId: picked ?? units[0]?.id ?? null, facilityId: me.memberships[0]?.facility?.id ?? null,
      is: (r) => me.memberships.some((m) => m.role === r) }}>
      {children}
    </Ctx.Provider>
  );
}

/** Fitur efektif untuk satu poli. Selama belum diketahui, fitur dianggap tidak ada. */
export function useFeature(unitId: string | null | undefined, feature: Feature): boolean {
  const q = useQuery({ queryKey: ["features", unitId], enabled: !!unitId, refetchInterval: 15000,
    queryFn: () => api.get<{ features: Feature[] }>(`/me/features?unit_id=${unitId}`) });
  return !!q.data?.features.includes(feature);
}

/** Aksi yang mengubah data: menampilkan galat dan menyegarkan semua data terkait. */
export function useAction<A, T>(fn: (a: A) => Promise<T>, done?: (t: T, a: A) => void) {
  const qc = useQueryClient(), toast = useToast();
  return useMutation({
    mutationFn: fn,
    onSuccess: async (t, a) => { await qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "me" }); done?.(t, a); },
    onError: (e) => toast(e.message, true),
  });
}
export const pollMs = DEMO ? 700 : 2000;
