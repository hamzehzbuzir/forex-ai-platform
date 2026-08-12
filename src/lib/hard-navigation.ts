export function navigateTo(path: string): void {
  window.location.assign(path);
}

export function replaceWith(path: string): void {
  window.location.replace(path);
}

export function navigateBack(fallback = "/dashboard"): void {
  if (window.history.length > 1) {
    window.history.back();
    return;
  }

  window.location.replace(fallback);
}
