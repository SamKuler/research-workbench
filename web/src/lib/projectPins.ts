import { computed, inject, onBeforeUnmount, provide, ref, watch, type InjectionKey } from 'vue';
import { api, ApiError, put } from './api';
import { canEditProject, projectRoleKey } from './access';

export type PinKind = 'document' | 'reference' | 'result' | 'task' | 'milestone';
interface ProjectPin { kind: PinKind; resource_id: string; pinned_at: string | null }
export const projectPinsKey: InjectionKey<ReturnType<typeof useProjectPins>> = Symbol('projectPins');

export function useProjectPins(projectId: () => string, onChange?: () => void) {
  const role = inject(projectRoleKey);
  const canEdit = computed(() => canEditProject(role?.value));
  const entries = ref<Record<string, string>>({}), pending = ref(new Set<string>());
  const loading = ref(false), ready = ref(false), error = ref(''), announcement = ref('');
  let generation = 0, request = 0;
  const key = (kind: PinKind, id: string) => `${kind}:${id}`;
  const isPinned = (kind: PinKind, id: string) => Boolean(entries.value[key(kind, id)]);
  const compare = (kind: PinKind, a: { id: string }, b: { id: string }) =>
    (entries.value[key(kind, b.id)] || '').localeCompare(entries.value[key(kind, a.id)] || '');
  async function refresh() {
    if (pending.value.size || loading.value) return;
    const seq = ++request, session = generation, id = projectId();
    loading.value = true;
    try {
      const rows = await api<ProjectPin[]>(`/pins?project_id=${encodeURIComponent(id)}`);
      if (session !== generation || seq !== request) return;
      entries.value = Object.fromEntries(rows.filter(row => row.pinned_at).map(row => [key(row.kind, row.resource_id), row.pinned_at!]));
      ready.value = true; error.value = '';
    } catch (cause) {
      if (session !== generation || seq !== request) return;
      error.value = '置顶状态读取失败，请重试。';
      if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) { entries.value = {}; ready.value = false; }
    } finally { if (session === generation && seq === request) loading.value = false; }
  }
  async function toggle(kind: PinKind, id: string, title: string) {
    const itemKey = key(kind, id);
    if (!canEdit.value || !ready.value || loading.value || pending.value.has(itemKey)) return;
    const session = generation, next = !isPinned(kind, id);
    pending.value.add(itemKey); error.value = ''; announcement.value = '';
    try {
      const saved = await put<ProjectPin>(`/pins/${kind}/${encodeURIComponent(id)}`, { pinned: next });
      if (session !== generation) return;
      if (saved.pinned_at) entries.value[itemKey] = saved.pinned_at;
      else delete entries.value[itemKey];
      announcement.value = `${title}${saved.pinned_at ? '已置顶' : '已取消置顶'}`;
      onChange?.();
    } catch (cause) {
      if (session !== generation) return;
      error.value = cause instanceof ApiError && cause.status === 403 ? '当前账号无权调整项目置顶。'
        : cause instanceof ApiError && cause.status === 404 ? '该内容已移除或当前账号无权访问。请刷新列表。'
        : '置顶操作失败，请重试。';
    } finally { if (session === generation) pending.value.delete(itemKey); }
  }
  watch(projectId, () => {
    generation++; entries.value = {}; pending.value = new Set(); ready.value = false; loading.value = false;
    error.value = ''; announcement.value = ''; void refresh();
  }, { immediate: true, flush: 'sync' });
  window.addEventListener('focus', refresh);
  onBeforeUnmount(() => { generation++; request++; window.removeEventListener('focus', refresh); });
  const state = { canEdit, loading, ready, error, announcement, isPinned, compare, refresh, toggle,
    isPending: (kind: PinKind, id: string) => pending.value.has(key(kind, id)) };
  provide(projectPinsKey, state);
  return state;
}
