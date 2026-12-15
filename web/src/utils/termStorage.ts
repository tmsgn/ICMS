const SELECTED_TERM_KEY = "icms_selected_term_id";

export function getSavedTermId(): number | null {
  try {
    const raw = window.sessionStorage.getItem(SELECTED_TERM_KEY);
    if (!raw) return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

export function setSavedTermId(termId: number | null): void {
  try {
    if (termId && termId > 0) {
      window.sessionStorage.setItem(SELECTED_TERM_KEY, String(termId));
    } else {
      window.sessionStorage.removeItem(SELECTED_TERM_KEY);
    }
  } catch {
    // ignore storage errors
  }
}
