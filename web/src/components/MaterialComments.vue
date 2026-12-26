<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle } from 'reka-ui';
import { useRoute } from 'vue-router';
import { X, RefreshCw } from 'lucide-vue-next';
import { api, post, patch, ApiError, date } from '../lib/api';
import { canEditProject, projectRoleKey } from '../lib/access';
import AppSelect from './ui/AppSelect.vue';

export type CommentAnchor = { kind: 'text'; quote: string } | { kind: 'slide'; slide_id: string };
interface MaterialComment {
  id: string;
  document_id: string;
  parent_id: string | null;
  body: string;
  document_version: number;
  anchor: CommentAnchor | null;
  author_name: string;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  deleted_at: string | null;
  version: number;
  can_edit: boolean;
  can_resolve: boolean;
}
const props = withDefaults(defineProps<{
  workspace: HTMLElement | null;
  documentId: string;
  version: number;
  kind: 'doc' | 'deck';
  readonly?: boolean;
  open?: boolean;
  selection?: CommentAnchor;
}>(), { readonly: false, open: true });
const emit = defineEmits<{
  'navigate-anchor': [anchor: CommentAnchor, version: number];
  'clear-selection': [];
  close: [];
  'open-request': [];
}>();
const route = useRoute();
let revealedComment: string | undefined;
const mentionMembers = ref<{ user_id: string; username: string; display_name: string }[]>([]);
const mentionsError = ref('');
async function loadMembers() {
  const activeSession = session;
  const projectId = route.params.projectId;
  mentionMembers.value = [];
  mentionsError.value = '';
  if (!projectId) return;
  try {
    const result = await api<{ user_id: string; username: string; display_name: string }[]>(`/projects/${projectId}/members`);
    if (activeSession === session) mentionMembers.value = result;
  } catch { if (activeSession === session) mentionsError.value = '成员列表读取失败，可输入 @用户名 提及成员'; }
}
const mentionOptions = computed(() => [
  { value: '', label: '@ 选择成员' },
  ...mentionMembers.value.map(member => ({ value: member.username, label: `${member.display_name} (@${member.username})` })),
]);
let mentionSelection: { textarea: HTMLTextAreaElement; start: number; end: number } | undefined;
let mentionFocus: HTMLTextAreaElement | undefined;
function captureMention(event: Event) {
  const textarea = (event.currentTarget as HTMLElement).closest('form')?.querySelector('textarea');
  mentionSelection = textarea ? { textarea, start: textarea.selectionStart, end: textarea.selectionEnd } : undefined;
  mentionFocus = undefined;
}
function insertMention(username: string) {
  if (!username || !mentionSelection) return;
  const { textarea, start, end } = mentionSelection;
  const prefix = start && !/\s/.test(textarea.value[start - 1]!) ? ' ' : '';
  const insertion = `${prefix}@${username} `;
  if (textarea.value.length - (end - start) + insertion.length > 10000) return;
  textarea.setRangeText(insertion, start, end, 'end');
  textarea.dispatchEvent(new Event('input', { bubbles: true }));
  mentionFocus = textarea;
  // Typeahead can select while closed; wait for its key event before focusing.
  requestAnimationFrame(() => {
    textarea.focus();
    mentionFocus = undefined;
  });
}
function restoreMentionFocus(event: Event) {
  if (mentionFocus) event.preventDefault();
}
async function revealLinkedComment() {
  const id = route.query.comment;
  if (typeof id !== 'string' || id === revealedComment || !comments.value.some(comment => comment.id === id)) return;
  revealedComment = id;
  showResolved.value = true;
  emit('open-request');
  await nextTick();
  document.getElementById(`comment-${id}`)?.scrollIntoView({ block: 'center' });
}
const role = inject(projectRoleKey, undefined);
const writable = computed(() => !props.readonly && (!role || canEditProject(role.value)));
const comments = ref<MaterialComment[]>([]);
const loading = ref(false);
const busy = ref(false);
const error = ref('');
const showResolved = ref(false);
const draft = ref('');
const draftAnchor = ref<CommentAnchor>();
const draftVersion = ref(props.version);
const replies = ref<Record<string, string>>({});
const replyOpen = ref<Record<string, boolean>>({});
const edits = ref<Record<string, { body: string; version: number }>>({});
const deleteId = ref<string>();
const sidebarWidth = 340;
const narrow = ref(false);
watch(() => props.workspace, (workspace, _, onCleanup) => {
  if (!workspace) return;
  // Keep the slide editor's 720px desktop layout when docking comments.
  const observer = new ResizeObserver(([entry]) => {
    narrow.value = entry.contentRect.width - sidebarWidth < 720;
  });
  observer.observe(workspace);
  onCleanup(() => observer.disconnect());
}, { immediate: true });
let session = 0;
let loadRequest = 0;
const locked = computed(() => busy.value || loading.value);
const threads = computed(() => {
  const children = new Map<string, MaterialComment[]>();
  for (const comment of comments.value) {
    if (comment.parent_id) {
      const group = children.get(comment.parent_id) || [];
      group.push(comment);
      children.set(comment.parent_id, group);
    }
  }
  return comments.value.filter(comment => !comment.parent_id && (showResolved.value || !comment.resolved_at))
    .map(root => ({ root, entries: [root, ...(children.get(root.id) || [])] }));
});
const resolvedCount = computed(() => comments.value.filter(comment => !comment.parent_id && comment.resolved_at).length);
const hasDraft = computed(() => Boolean(draft.value.trim() || Object.values(replies.value).some(value => value.trim()) || Object.keys(edits.value).length));
defineExpose({ hasDraft, refresh });

function anchorLabel(anchor: CommentAnchor) {
  return anchor.kind === 'text' ? anchor.quote : '引用幻灯片';
}
async function load() {
  const request = ++loadRequest;
  const documentId = props.documentId;
  loading.value = true;
  try {
    const result = await api<MaterialComment[]>(`/documents/${documentId}/comments?include_resolved=true`);
    if (request !== loadRequest) return;
    comments.value = result;
    await revealLinkedComment();
  } catch (reason) {
    if (request === loadRequest) error.value = reason instanceof Error ? reason.message : '读取评论失败';
  } finally {
    if (request === loadRequest) loading.value = false;
  }
}
async function refresh() {
  error.value = '';
  await load();
}
async function mutate(action: (documentId: string) => Promise<unknown>, success: () => void) {
  if (!writable.value || locked.value) return;
  const activeSession = session;
  busy.value = true;
  error.value = '';
  try {
    await action(props.documentId);
    if (session !== activeSession) return;
    success();
    await load();
  } catch (reason) {
    if (session !== activeSession) return;
    error.value = reason instanceof ApiError && reason.status === 409
      ? '评论已被更新。草稿已保留，请核对最新内容后重试。'
      : reason instanceof Error ? reason.message : '操作失败，草稿已保留';
    if (reason instanceof ApiError && [403, 409].includes(reason.status)) await load();
  } finally {
    if (session === activeSession) busy.value = false;
  }
}
function submitRoot() {
  const body = draft.value.trim();
  if (!body) return;
  const anchor = draftAnchor.value;
  const documentVersion = anchor ? draftVersion.value : props.version;
  void mutate(id => post(`/documents/${id}/comments`, { body, document_version: documentVersion, ...(anchor ? { anchor } : {}) }), () => {
    draft.value = '';
    clearAnchor();
  });
}
function submitReply(root: MaterialComment) {
  const body = replies.value[root.id]?.trim();
  if (!body) return;
  void mutate(id => post(`/documents/${id}/comments`, { body, parent_id: root.id, document_version: root.document_version }), () => {
    delete replies.value[root.id];
    delete replyOpen.value[root.id];
  });
}
function edit(comment: MaterialComment) {
  edits.value[comment.id] = { body: comment.body, version: comment.version };
}
function saveEdit(comment: MaterialComment, useLatest = false) {
  const entry = edits.value[comment.id];
  if (!entry?.body.trim() || !comment.can_edit) return;
  const version = useLatest ? comment.version : entry.version;
  void mutate(id => patch(`/documents/${id}/comments/${comment.id}`, { body: entry.body.trim(), version }), () => {
    delete edits.value[comment.id];
  });
}
function resolve(comment: MaterialComment) {
  if (!comment.can_resolve) return;
  void mutate(id => patch(`/documents/${id}/comments/${comment.id}`, { resolved: !comment.resolved_at, version: comment.version }), () => {});
}
function remove(comment: MaterialComment) {
  if (!comment.can_edit) return;
  void mutate(id => api(`/documents/${id}/comments/${comment.id}?version=${comment.version}`, { method: 'DELETE' }), () => {
    deleteId.value = undefined;
    delete edits.value[comment.id];
  });
}
function clearAnchor() {
  draftAnchor.value = undefined;
  emit('clear-selection');
}
function close() {
  emit('close');
}
watch(() => props.documentId, () => {
  revealedComment = undefined;
  session++;
  comments.value = [];
  busy.value = false;
  error.value = '';
  draft.value = '';
  replies.value = {};
  replyOpen.value = {};
  edits.value = {};
  deleteId.value = undefined;
  draftAnchor.value = undefined;
  void load();
  void loadMembers();
}, { immediate: true });
watch(() => props.selection, selection => {
  draftAnchor.value = selection ? { ...selection } : undefined;
  draftVersion.value = props.version;
}, { immediate: true, deep: true });
watch(() => route.query.comment, id => {
  revealedComment = undefined;
  if (typeof id === 'string') void load();
});
watch(() => props.version, () => { void load(); });
watch(() => props.open, open => { if (open) void load(); });
onBeforeUnmount(() => {
  session++;
  loadRequest++;
});
</script>

<template>
  <DialogRoot :open="open" :modal="narrow" @update:open="!$event && close()">
    <DialogPortal :disabled="!narrow">
      <DialogOverlay v-if="narrow" class="comments-overlay" />
      <DialogContent as-child :aria-describedby="undefined" @open-auto-focus="!narrow && $event.preventDefault()"
        @interact-outside="!narrow && $event.preventDefault()">
        <aside class="material-comments" :class="{ 'comments-drawer': narrow }"
          :style="narrow ? undefined : { width: `${sidebarWidth}px` }" :aria-busy="locked">
          <header class="comments-heading">
            <DialogTitle class="dialog-title" as="h2">评论</DialogTitle>
            <div class="heading-actions">
              <button type="button" aria-label="刷新评论" :disabled="locked" @click="refresh"><RefreshCw :size="16" /></button>
              <button type="button" aria-label="关闭评论" @click="close"><X :size="18" /></button>
            </div>
          </header>
          <div class="comments-filter">
            <label><input v-model="showResolved" type="checkbox" />显示已解决<span v-if="resolvedCount">（{{ resolvedCount }}）</span></label>
            <span v-if="!writable" class="comment-meta">只读</span>
          </div>
          <p v-if="mentionsError" class="comment-meta">{{ mentionsError }}</p>
          <p v-if="error" role="alert" class="comments-error">{{ error }}</p>
          <div class="comments-scroll">
            <p v-if="loading && !comments.length" role="status" class="comments-empty">正在读取评论…</p>
            <p v-else-if="!threads.length" class="comments-empty">{{ comments.length ? '当前没有待处理评论' : '暂无评论' }}</p>
            <section v-for="thread in threads" :key="thread.root.id" class="comment-thread" :aria-label="`${thread.root.author_name} 的评论线程`">
              <div v-if="thread.root.anchor" class="comment-reference">
                <button type="button" @click="emit('navigate-anchor', thread.root.anchor!, thread.root.document_version)">
                  {{ anchorLabel(thread.root.anchor) }}
                </button>
                <span>v{{ thread.root.document_version }}<template v-if="thread.root.document_version !== version"> · 历史版本引用</template></span>
              </div>
              <div class="thread-status">
                <span v-if="thread.root.resolved_at">已解决</span>
                <span v-else-if="!thread.root.anchor">{{ kind === 'deck' ? '演示稿' : '文档' }} · v{{ thread.root.document_version }}</span>
                <button v-if="writable && thread.root.can_resolve" type="button" :disabled="locked" @click="resolve(thread.root)">{{ thread.root.resolved_at ? '重新打开' : '解决' }}</button>
              </div>
              <article v-for="comment in thread.entries" :key="comment.id" :id="`comment-${comment.id}`" class="comment-entry" :class="{ reply: comment.parent_id }">
                <header class="comment-byline"><strong>{{ comment.author_name }}</strong><time :datetime="comment.created_at">{{ date(comment.created_at) }}</time></header>
                <p v-if="comment.deleted_at" class="comment-meta">评论已删除</p>
                <p v-else class="comment-body">{{ comment.body }}</p>
                <form v-if="edits[comment.id]" class="comment-form" @submit.prevent="saveEdit(comment)">
                  <label>编辑评论<textarea v-model="edits[comment.id]!.body" rows="3" maxlength="10000" :disabled="locked" :readonly="!writable" /></label>
                  <label v-if="mentionMembers.length" class="mention-select">提及成员<AppSelect model-value="" aria-label="选择要提及的成员" :options="mentionOptions" :disabled="locked" @pointerdown="captureMention" @keydown="captureMention" @update:model-value="insertMention" @close-auto-focus="restoreMentionFocus" /></label>
                  <p v-if="edits[comment.id]!.version !== comment.version" class="comment-conflict">上方为最新内容，编辑框保留你的草稿。</p>
                  <p v-if="!comment.can_edit || !writable" class="comment-conflict">编辑权限已变更，草稿可复制保存。</p>
                  <div class="comment-actions">
                    <button v-if="edits[comment.id]!.version !== comment.version" type="button" class="primary"
                      :disabled="locked || !writable || !comment.can_edit || !edits[comment.id]!.body.trim()" @click="saveEdit(comment, true)">按最新版本提交草稿</button>
                    <button v-else type="submit" class="primary" :disabled="locked || !writable || !comment.can_edit || !edits[comment.id]!.body.trim()">保存</button>
                    <button type="button" :disabled="busy" @click="delete edits[comment.id]">取消</button>
                  </div>
                </form>
                <div v-else-if="writable && comment.can_edit" class="comment-actions">
                  <template v-if="deleteId === comment.id">
                    <span>删除这条评论？</span>
                    <button type="button" class="delete-comment" :disabled="locked" @click="remove(comment)">确认删除</button>
                    <button type="button" :disabled="busy" @click="deleteId = undefined">取消</button>
                  </template>
                  <template v-else>
                    <button type="button" :disabled="locked" @click="edit(comment)">编辑</button>
                    <button type="button" :disabled="locked" @click="deleteId = comment.id">删除</button>
                  </template>
                </div>
              </article>
              <template v-if="writable">
                <form v-if="replyOpen[thread.root.id]" class="comment-form reply-form" @submit.prevent="submitReply(thread.root)">
                  <label>回复<textarea v-model="replies[thread.root.id]" rows="2" maxlength="10000" :disabled="locked" /></label>
                  <label v-if="mentionMembers.length" class="mention-select">提及成员<AppSelect model-value="" aria-label="选择要提及的成员" :options="mentionOptions" :disabled="locked" @pointerdown="captureMention" @keydown="captureMention" @update:model-value="insertMention" @close-auto-focus="restoreMentionFocus" /></label>
                  <div class="comment-actions"><button class="primary" type="submit" :disabled="locked || !replies[thread.root.id]?.trim()">发送回复</button>
                    <button type="button" :disabled="busy" @click="replyOpen[thread.root.id] = false">收起</button></div>
                </form>
                <button v-else type="button" class="reply-button" :disabled="locked" @click="replyOpen[thread.root.id] = true">{{ replies[thread.root.id]?.trim() ? '继续回复' : '回复' }}</button>
              </template>
            </section>
          </div>
          <form v-if="writable" class="new-comment comment-form" @submit.prevent="submitRoot">
            <div v-if="draftAnchor" class="new-reference">
              <div><span>{{ anchorLabel(draftAnchor) }}</span><small>v{{ draftVersion }}{{ draftVersion !== version ? ' · 历史版本引用' : '' }}</small></div>
              <button type="button" aria-label="移除评论引用" :disabled="busy" @click="clearAnchor"><X :size="14" /></button>
            </div>
            <label>添加评论<textarea v-model="draft" rows="3" maxlength="10000" :disabled="locked" /></label>
            <label v-if="mentionMembers.length" class="mention-select">提及成员<AppSelect model-value="" aria-label="选择要提及的成员" :options="mentionOptions" :disabled="locked" @pointerdown="captureMention" @keydown="captureMention" @update:model-value="insertMention" @close-auto-focus="restoreMentionFocus" /></label>
            <div class="comment-actions"><button class="primary" type="submit" :disabled="locked || !draft.trim()">发送</button></div>
          </form>
        </aside>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.material-comments { max-width: 100%; min-width: 0; min-height: 0; display: flex; flex-shrink: 0; flex-direction: column; overflow-y: auto; overscroll-behavior: contain; background: var(--surface); border-left: 1px solid var(--border); }
.comments-heading { display: flex; align-items: center; justify-content: space-between; padding: var(--space-3) var(--space-4) var(--space-2); gap: var(--space-2); }
.comments-heading h2 { margin: 0; }
.heading-actions { display: flex; gap: 2px; }
.heading-actions button { padding: 8px; border-color: transparent; background: transparent; }
.heading-actions button:hover:not(:disabled) { background: var(--control-hover); border-color: transparent; }
.comments-filter { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0 var(--space-4) var(--space-3); border-bottom: 1px solid var(--border); }
.comments-filter label { display: flex; flex-direction: row; align-items: center; gap: 6px; font-weight: 400; }
.comments-filter input { width: 16px; min-height: 16px; margin: 0; accent-color: var(--accent); }
.comments-scroll { flex: 1 0 8rem; overflow-y: auto; }
.comments-empty { margin: 0; padding: 24px 16px; color: var(--muted); }
.comments-error { margin: 0; padding: 12px 16px; color: var(--danger); overflow-wrap: anywhere; border-bottom: 1px solid var(--border); }
.comment-thread { padding: var(--space-4); border-bottom: 1px solid var(--border); }
.comment-reference { border-left: 2px solid var(--border); padding-left: 10px; margin-bottom: 8px; }
.comment-reference button { display: block; width: 100%; text-align: left; white-space: pre-wrap; overflow-wrap: anywhere; padding: 0; min-height: 28px; border: 0; background: transparent; color: var(--accent); font-weight: 400; }
.comment-reference button:hover { background: transparent; text-decoration: underline; }
.comment-reference span, .comment-meta, .comment-byline time, .thread-status, .new-reference small { color: var(--muted); font-size: 12px; }
.thread-status { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.thread-status button { margin-left: auto; padding: 4px 8px; min-height: 30px; border-color: transparent; background: transparent; font-size: 12px; color: var(--accent); }
.thread-status button:hover:not(:disabled) { background: var(--control-hover); border-color: transparent; }
.comment-entry { padding-top: 8px; }
.comment-entry.reply { border-left: 1px solid var(--border); padding-left: 12px; margin-top: 12px; }
.comment-byline { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; }
.comment-byline strong { font-size: 13px; overflow-wrap: anywhere; }
.comment-body { margin: 6px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.comment-meta { margin: 6px 0; }
.comment-actions { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin-top: 6px; }
.comment-actions button, .reply-button { min-height: 30px; padding: 4px 8px; font-size: 12px; }
.comment-actions button:not(.primary), .reply-button { border-color: transparent; background: transparent; }
.comment-actions button:not(.primary):hover:not(:disabled), .reply-button:hover:not(:disabled) { background: var(--control-hover); border-color: transparent; }
.comment-actions span { font-size: 12px; }
.comment-actions .delete-comment { color: var(--danger); }
.reply-button { color: var(--accent); margin-top: 8px; }
.comment-form { margin-top: 10px; }
.mention-select { display: flex; flex-direction: row; align-items: center; gap: 8px; font-size: 12px; margin-top: 8px; }
.mention-select :deep(.app-select-trigger) { flex: 1; min-width: 0; font-size: 12px; }
.comment-form textarea { min-height: 68px; max-height: 220px; }
.comment-conflict { font-size: 12px; color: var(--danger); margin: 8px 0; }
.new-comment { margin: 0; padding: var(--space-3) var(--space-4) var(--space-4); border-top: 1px solid var(--border); }
.new-reference { display: flex; gap: 8px; justify-content: space-between; align-items: flex-start; padding-bottom: 10px; }
.new-reference > div { min-width: 0; }
.new-reference span { display: block; font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 90px; overflow-y: auto; }
.new-reference small { display: block; margin-top: 4px; }
.new-reference button { padding: 4px; min-height: 28px; min-width: 28px; border-color: transparent; background: transparent; }
.new-reference button:hover:not(:disabled) { background: var(--control-hover); border-color: transparent; }
.comments-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.comments-drawer { position: fixed; right: 0; top: 0; bottom: 0; width: min(380px, 100vw); max-height: 100dvh; z-index: 121; box-shadow: -8px 0 32px rgb(0 0 0 / 12%); }
@media (max-height: 600px) {
  .comments-scroll { flex-basis: auto; overflow: visible; }
}
@media (max-width: 700px) {
  .comment-actions button, .reply-button, .thread-status button, .heading-actions button { min-height: 40px; }
  .new-comment { padding-bottom: max(16px, env(safe-area-inset-bottom)); }
}
</style>
