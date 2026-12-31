const KEYS = new Set(["Tab", "Escape", "Enter", " ", "Home", "End", "PageUp", "PageDown"]);

/**
 * The focus ring is for people who work with the keyboard. Browsers also show it on a field that was
 * clicked or that a page chose itself (sign-in), and on a link when its window comes back to the
 * front. ``data-pointer`` on <html> hides it there (index.css): from the start, and from each click
 * or touch, until a key moves around the page.
 */
export function trackFocusRing(root: HTMLElement = document.documentElement): void {
  const hide = () => root.setAttribute("data-pointer", "");
  hide();
  window.addEventListener("pointerdown", hide, true);
  window.addEventListener(
    "keydown",
    (e) => {
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      const typing = (e.target as HTMLElement | null)?.matches?.("input:not([type=radio], [type=checkbox]), textarea");
      if (e.key === "Tab" || (!typing && (KEYS.has(e.key) || e.key.startsWith("Arrow")))) root.removeAttribute("data-pointer");
    },
    true,
  );
}
