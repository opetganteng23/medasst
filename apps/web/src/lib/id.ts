/** Kunci acak 128 bit. crypto.randomUUID tidak ada di alamat http selain localhost, misalnya saat dibuka lewat IP jaringan. */
export const randomKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
