<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { DialogRoot, DialogTrigger, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogClose } from 'reka-ui';
import { Bell, X, RefreshCw, Check } from 'lucide-vue-next';
import { api, date, post } from '../lib/api';

interface Notice { id: string; kind: string; title: string; body: string; created_at: string; read_at: string | null; resolved_at: string | null; href: string }
interface Inbox { items: Notice[]; unread_count: number; has_more: boolean }
const router = useRouter();
const open = ref(false);
const unreadOnly = ref(false);
const count = ref(0);
const items = ref<Notice[]>([]);
const hasMore = ref(false);
const busy = ref(false);
const error = ref('');
let generation = 0;
let controller: AbortController | undefined;
let countController: AbortController | undefined;
let timer: ReturnType<typeof setInterval> | undefined;

async function refreshCount() {
  if (busy.value || document.hidden || open.value) return;
  countController?.abort();
  countController = new AbortController();
  try { count.value = (await api<Inbox>('/notifications?unread=true&limit=1', { signal: countController.signal })).unread_count; }
  catch { /* Opening the inbox exposes retryable request errors. */ }
}
async function load(append = false) {
  controller?.abort();
  const active = ++generation;
  controller = new AbortController();
  busy.value = true;
  error.value = '';
  try {
    const result = await api<Inbox>(`/notifications?unread=${unreadOnly.value}&limit=20&offset=${append ? items.value.length : 0}`, { signal: controller.signal });
    if (active !== generation) return;
    items.value = append ? [...items.value, ...result.items.filter(item => !items.value.some(old => old.id === item.id))] : result.items;
    count.value = result.unread_count;
    hasMore.value = result.has_more;
  } catch (reason) {
    if (active === generation) error.value = reason instanceof Error ? reason.message : '读取通知失败';
  } finally { if (active === generation) busy.value = false; }
}
async function markRead(item?: Notice) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    await post(item ? `/notifications/${item.id}/read` : '/notifications/read-all', {});
    await load();
  } catch (reason) { error.value = reason instanceof Error ? reason.message : '更新通知失败'; }
  finally { busy.value = false; }
}
async function visit(item: Notice) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    await post(`/notifications/${item.id}/read`, {});
    open.value = false;
    await router.push(item.href);
    busy.value = false;
    await refreshCount();
  } catch (reason) { error.value = reason instanceof Error ? reason.message : '打开通知失败'; }
  finally { busy.value = false; }
}
watch(open, value => { if (value) { countController?.abort(); void load(); } });
watch(unreadOnly, () => { void load(); });
onMounted(() => { void refreshCount(); timer = setInterval(refreshCount, 30000); });
onBeforeUnmount(() => { generation++; controller?.abort(); countController?.abort(); clearInterval(timer); });
</script>

<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger class="notifications-trigger" :aria-label="`通知${count ? `，${count} 条未读` : ''}`">
      <Bell :size="19" /><span v-if="count" class="notification-badge" aria-hidden="true">{{ count > 99 ? '99+' : count }}</span>
    </DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="notifications-overlay" />
      <DialogContent class="notifications-drawer" :aria-describedby="undefined">
        <header><DialogTitle class="dialog-title" as="h2">通知</DialogTitle><DialogClose aria-label="关闭通知"><X :size="20" /></DialogClose></header>
        <div class="notifications-toolbar">
          <div class="notification-filters" aria-label="通知筛选">
            <button type="button" :aria-pressed="!unreadOnly" :disabled="busy" @click="unreadOnly = false">全部</button>
            <button type="button" :aria-pressed="unreadOnly" :disabled="busy" @click="unreadOnly = true">未读 <span v-if="count">{{ count }}</span></button>
          </div>
          <button type="button" :disabled="busy" aria-label="刷新通知" @click="load()"><RefreshCw :size="16" /></button>
          <button type="button" :disabled="busy || !count" @click="markRead()">全部已读</button>
        </div>
        <p v-if="error" class="notification-error" role="alert">{{ error }} <button :disabled="busy" @click="load()">重试</button></p>
        <div class="notification-list" :aria-busy="busy">
          <p v-if="busy && !items.length" class="notification-empty" role="status">正在读取通知…</p>
          <p v-else-if="!items.length && !error" class="notification-empty">{{ unreadOnly ? '当前没有未读通知' : '暂无通知' }}</p>
          <article v-for="item in items" :key="item.id" :class="{ unread: !item.read_at && !item.resolved_at }">
            <a :href="item.href" @click.prevent="visit(item)"><strong>{{ item.title }}</strong><p v-if="item.body">{{ item.body }}</p></a>
            <div class="notification-meta"><time :datetime="item.created_at">{{ date(item.created_at) }}</time><span v-if="item.resolved_at">已解除</span>
              <button v-if="!item.read_at" type="button" :disabled="busy" :aria-label="`标记为已读：${item.title}`" @click="markRead(item)"><Check :size="14" />标为已读</button>
            </div>
          </article>
          <button v-if="hasMore" type="button" class="notification-more" :disabled="busy" @click="load(true)">{{ busy ? '正在读取…' : '加载更多' }}</button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.notifications-trigger { position: relative; display: inline-flex; align-items: center; justify-content: center; min-width: 38px; min-height: 38px; border-color: transparent; background: transparent; }
.notifications-trigger:hover { background: var(--control-hover); border-color: transparent; }
.notification-badge { position: absolute; top: 0; right: -3px; min-width: 17px; padding: 1px 4px; border-radius: 10px; background: var(--accent); color: white; font-size: 10px; line-height: 16px; }
.notifications-overlay { position: fixed; inset: 0; z-index: 140; background: rgb(20 28 36 / 32%); }
.notifications-drawer { position: fixed; top: 0; bottom: 0; right: 0; z-index: 141; width: min(392px, 100vw); display: flex; flex-direction: column; background: var(--surface); box-shadow: -8px 0 32px rgb(0 0 0 / 12%); padding-bottom: env(safe-area-inset-bottom); }
.notifications-drawer header { display: flex; align-items: center; justify-content: space-between; padding: var(--space-4) var(--panel-padding); border-bottom: 1px solid var(--border); }
.notifications-drawer header button { border-color: transparent; background: transparent; min-width: 34px; min-height: 34px; padding: 6px; }
.notifications-drawer header button:hover { background: var(--control-hover); border-color: transparent; }
.notifications-drawer h2 { margin: 0; }
.notifications-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1); padding: var(--space-2) var(--panel-padding); border-bottom: 1px solid var(--border); }
.notification-filters { display: flex; flex: 1; gap: var(--space-1); }
.notification-filters button { border-radius: var(--menu-item-radius); padding-inline: var(--space-3); border-color: transparent; background: transparent; }
.notification-filters [aria-pressed="true"] { color: var(--accent); background: #e5eff3; font-weight: 600; }
.notifications-toolbar button { font-size: 12px; border-color: transparent; background: transparent; }
.notifications-toolbar button:hover:not(:disabled) { background: var(--control-hover); border-color: transparent; }
.notification-list { min-height: 0; flex: 1; overflow-y: auto; overscroll-behavior: contain; }
.notification-list article { border-bottom: 1px solid var(--border); padding: var(--space-4) var(--panel-padding); }
.notification-list article.unread { background: #f5f9fb; }
.notification-list a { display: block; color: inherit; text-decoration: none; overflow-wrap: anywhere; }
.notification-list a:hover strong { color: var(--accent); }
.notification-list strong { font-size: 14px; font-weight: 500; }
.notification-list .unread strong { font-weight: 600; }
.notification-list .unread strong::before { content: ''; display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--accent); margin-right: 8px; vertical-align: 2px; }
.notification-list p { margin: 8px 0; white-space: pre-wrap; color: var(--muted); font-size: 13px; }
.notification-meta { display: flex; gap: 10px; align-items: center; margin-top: 10px; color: var(--muted); font-size: 12px; }
.notification-meta button { margin-left: auto; display: inline-flex; align-items: center; gap: 4px; font-size: 12px; border-color: transparent; background: transparent; padding: 4px 8px; min-height: 30px; }
.notification-meta button:hover:not(:disabled) { background: var(--control-hover); border-color: transparent; }
.notification-error, .notification-empty { padding: 20px; margin: 0; }
.notification-error { color: var(--danger); }
.notification-more { display: block; margin: 12px auto; }
@media (max-width: 700px) { .notifications-trigger { min-width: 44px; min-height: 44px; } .notifications-drawer button { min-height: 44px; } }
</style>
