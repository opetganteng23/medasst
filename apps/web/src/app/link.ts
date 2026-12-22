import { DEMO } from "../api/client";

let token = "";
export const linkToken = () => token;
export const clearLinkToken = () => { token = ""; };

/** Tautan undangan dan reset berbentuk `...#token=xxx`. Tokennya langsung dihapus dari alamat supaya tidak
    tersisa di riwayat browser. Dipanggil sebelum router membaca alamat. */
export function takeLinkToken() {
  const found = /^#token=([\w-]+)$/.exec(location.hash);
  if (DEMO || !found) return;
  token = found[1];
  history.replaceState(null, "", "#/password-baru");
}
