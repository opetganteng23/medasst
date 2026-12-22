import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider, createHashRouter, createMemoryRouter } from "react-router";
import { DEMO, PREVIEW } from "./api/client";
import { ApiError } from "./api/errors";
import { takeLinkToken } from "./app/link";
import { routes } from "./app/routes";
import { setMe } from "./app/session";
import { ToastProvider } from "./components/ui";
import "./index.css";

/** Sesi yang berakhir, atau MFA yang belum selesai, ketahuan dari jawaban mana pun. */
function onError(e: Error) {
  if (!(e instanceof ApiError)) return;
  if (e.code === "NOT_AUTHENTICATED" && client.getQueryData(["me"])) setMe(client, null);
  if (e.code === "MFA_REQUIRED" || e.code === "CSRF_FAILED") void client.invalidateQueries({ queryKey: ["me"] });
}
const client = new QueryClient({
  queryCache: new QueryCache({ onError }), mutationCache: new MutationCache({ onError }),
  defaultOptions: { queries: { retry: (n, e) => !DEMO && n < 1 && !(e instanceof ApiError && e.status > 0 && e.status < 500) } },
});
takeLinkToken();
// Hash dipakai supaya halaman bisa dimuat ulang dari server berkas statis mana pun.
const router = PREVIEW ? createMemoryRouter(routes) : createHashRouter(routes);
if (DEMO) void import("./api/demo/db").then((m) => m.onOtherTab(() => client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "me" })));

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <ToastProvider><RouterProvider router={router} /></ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
);
