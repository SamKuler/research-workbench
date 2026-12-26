import { nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';

/** Per-tab list preferences and scroll position, isolated by project and list. */
export function useListState(
  scope: string,
  projectId: () => string,
  ready: () => boolean,
  getScrollTarget?: () => HTMLElement | null,
) {
  const filters = ref<Record<string, string>>({});
  let storageKey = '', scrollTop = 0, restored = false, frame = 0, disposed = false;
  function save() {
    try { sessionStorage.setItem(storageKey, JSON.stringify({ filters: filters.value, scrollTop })); }
    catch { /* Storage may be disabled by the browser. */ }
  }
  function captureScroll() {
    if (!ready() || disposed) return;
    const target = getScrollTarget?.();
    if (getScrollTarget && !target) return;
    scrollTop = target ? target.scrollTop : window.scrollY;
    save();
  }
  function setFilters(next: Record<string, string>) {
    filters.value = { ...next };
    save();
  }
  function resetScroll() {
    scrollTop = 0;
    restored = false;
    save();
    void restoreScroll();
  }
  async function restoreScroll() {
    if (!ready() || restored || disposed) return;
    const key = storageKey;
    await nextTick();
    if (!ready() || restored || disposed || key !== storageKey) return;
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!ready() || restored || disposed || key !== storageKey) return;
      const target = getScrollTarget?.();
      if (getScrollTarget && !target) return;
      if (target) target.scrollTop = scrollTop;
      else window.scrollTo({ top: scrollTop, behavior: 'instant' });
      restored = true;
    });
  }
  watch(projectId, (id) => {
    cancelAnimationFrame(frame);
    storageKey = `workbench:list:${encodeURIComponent(id)}:${encodeURIComponent(scope)}`;
    filters.value = {};
    scrollTop = 0;
    restored = false;
    try {
      const stored = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
      if (stored && typeof stored === 'object') {
        if (stored.filters && typeof stored.filters === 'object' && !Array.isArray(stored.filters))
          filters.value = Object.fromEntries(Object.entries(stored.filters).filter((entry): entry is [string, string] => typeof entry[1] === 'string'));
        if (Number.isFinite(stored.scrollTop) && stored.scrollTop >= 0) scrollTop = stored.scrollTop;
      }
    } catch { /* Invalid saved data falls back to an empty list state. */ }
  }, { immediate: true, flush: 'sync' });
  watch(ready, (value) => {
    if (value) void restoreScroll();
    else { restored = false; cancelAnimationFrame(frame); }
  }, { immediate: true, flush: 'post' });
  onBeforeRouteLeave(captureScroll);
  onBeforeRouteUpdate((to, from) => {
    if (to.params.projectId !== from.params.projectId) captureScroll();
  });
  window.addEventListener('pagehide', captureScroll);
  onBeforeUnmount(() => {
    window.removeEventListener('pagehide', captureScroll);
    captureScroll();
    disposed = true;
    cancelAnimationFrame(frame);
  });
  return { filters, setFilters, captureScroll, restoreScroll, resetScroll };
}
