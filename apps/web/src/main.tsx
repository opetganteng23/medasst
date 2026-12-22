import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider, createHashRouter, createMemoryRouter } from "react-router";
import { DEMO, PREVIEW } from "./api/client";
import { routes } from "./app/routes";
import { ToastProvider } from "./components/ui";
import "./index.css";

const client = new QueryClient({ defaultOptions: { queries: { retry: DEMO ? false : 1 } } });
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
