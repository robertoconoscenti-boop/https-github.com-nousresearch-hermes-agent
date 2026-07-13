// A PTY attachment identifies a browser tab's live TUI process. sessionStorage
// survives reloads in that tab but is deliberately not shared with sibling tabs.
const PTY_ATTACH_TOKEN_KEY = "hermes.pty.token.chat";

export function ptyAttachToken(rotate = false): string {
  let token = "";
  if (!rotate) {
    try {
      token = window.sessionStorage.getItem(PTY_ATTACH_TOKEN_KEY) ?? "";
    } catch {
      /* private mode / storage blocked */
    }
  }
  if (!token) {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    token = Array.from(bytes, (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
    try {
      window.sessionStorage.setItem(PTY_ATTACH_TOKEN_KEY, token);
    } catch {
      /* ignore */
    }
  }
  return token;
}
