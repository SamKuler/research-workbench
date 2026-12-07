<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import {
  ArrowLeft,
  History,
  MessageSquare,
  BookOpen,
  Maximize2,
  Minimize2,
  ChartNoAxesCombined,
  Download,
  Plus,
  RefreshCw,
  Save,
} from "lucide-vue-next";
import AppSelect from "./ui/AppSelect.vue";
import EditorPopover, { type EditorAnchor } from "./EditorPopover.vue";
import ResultPicker, { type ResultChoice } from "./ResultPicker.vue";
import { snapshotResult } from "../lib/resultSnapshot";
import { resultNativeChart } from "../lib/resultNativeChart";
import HistoryPanel from "./HistoryPanel.vue";
import MaterialComments, { type CommentAnchor } from "./MaterialComments.vue";
import ReferencePicker, { type CitationSnapshot } from "./ReferencePicker.vue";
import { api, ApiError, post, put } from "../lib/api";
import { materialPath, materialKindLabel } from "../lib/materials";
import type { Document, DocumentSummary, Project, Result } from "../lib/types";

interface ResultReference {
  result_id: string;
  revision: number | null;
  rendered_revision: number;
  title: string;
  run_id: string;
}

interface DeckContent {
  source_document?: { id: string; version: number; title: string };
  slides?: Array<{ id: string; elements: Array<{ type?: string; result_reference?: ResultReference }> }>;
}

interface DeckDraft {
  title: string;
  content: DeckContent;
}

const props = defineProps<{ projectId: string; itemId?: string }>();
const route = useRoute();
const router = useRouter();
const documents = shallowRef<DocumentSummary[]>([]);
const current = shallowRef<Document>();
const draft = shallowRef<DeckDraft>();
const title = ref("");
const titleInput = ref<HTMLInputElement>();
const titleBlank = computed(() => !title.value.trim());
const sourceDocument = computed(() => (draft.value?.content ?? current.value?.content as DeckContent | undefined)?.source_document);
const frame = ref<HTMLIFrameElement>();
const editorReady = ref(false);
const canCreate = ref(false);
const canEdit = computed(() => canCreate.value && !current.value?.archived_at);
const materialOptions = computed(() => {
  const materials = current.value && !documents.value.some((entry) => entry.id === current.value?.id)
    ? [current.value, ...documents.value]
    : documents.value;
  return materials.map((material) => ({
    value: material.id,
    label: `${materialKindLabel(material.kind)} · ${material.title}`,
  }));
});
const loading = ref(true);
const saving = ref(false);
const creating = ref(false);
const dirty = ref(false);
const historyOpen = ref(false);
const commentsPanel = ref<InstanceType<typeof MaterialComments>>();
const commentsOpen = ref(false);
const commentSelection = ref<CommentAnchor>();
const commentNotice = ref('');
async function openComments() {
  if (commentsOpen.value) { commentsOpen.value = false; return; }
  commentNotice.value = '';
  const generation = viewGeneration;
  const saved = await ensureSaved();
  if (generation !== viewGeneration) return;
  if (!saved) { if (!titleError.value) saveError.value ||= '请先保存演示稿，再添加评论。'; return; }
  if (!commentsPanel.value?.hasDraft) commentSelection.value = selectedSlideId.value ? { kind: 'slide', slide_id: selectedSlideId.value } : undefined;
  commentsOpen.value = true;
}
function navigateComment(anchor: CommentAnchor, version: number) {
  if (dirty.value || version !== current.value?.version) {
    commentNotice.value = `这条评论引用已保存的 v${version}，可在历史记录中查看。`;
    historyOpen.value = true;
    return;
  }
  if (anchor.kind === 'slide' && !selectSlide(anchor.slide_id)) commentNotice.value = '当前演示稿中找不到该页，请查看引用版本。';
}
watch(() => props.itemId, () => { commentsOpen.value = false; commentSelection.value = undefined; commentNotice.value = ''; });
const restoring = ref(false);
const restoreError = ref("");
const error = ref("");
const saveError = ref("");
const titleError = ref("");
const resultError = ref("");
const resultNotice = ref("");
const selectedSlideId = ref<string>();
const activePicker = ref<"reference" | "result">();
let frameSelection: Range | undefined;
let insertionRequest = 0;
let frameAnchor = new DOMRect();
const focused = ref(false);
const frameVersion = ref(0);
const inserting = ref(false);
const refreshing = ref(false);
let viewGeneration = 0;
let listingProject = "";
let saveTimer: ReturnType<typeof setTimeout>;
let refreshTimer: ReturnType<typeof setInterval>;
let inFlightSave: Promise<void> | undefined;
let editorTimer: ReturnType<typeof setTimeout>;
let pendingTitleFocus = route.query.new === "1" ? props.itemId : undefined;

const deckPath = (id: string) => materialPath(props.projectId, id, "deck");
const errorText = (error: unknown) =>
  error instanceof Error ? error.message : "操作失败";

async function load() {
  const generation = ++viewGeneration;
  historyOpen.value = false;
  restoring.value = false;
  restoreError.value = "";
  const { projectId, itemId } = props;
  if (pendingTitleFocus !== itemId) pendingTitleFocus = undefined;
  if (listingProject !== projectId) {
    documents.value = [];
    listingProject = projectId;
  }
  clearTimeout(saveTimer);
  clearTimeout(editorTimer);
  if (!itemId) {
    current.value = undefined;
    draft.value = undefined;
    title.value = "";
  }
  dirty.value = false;
  if (current.value?.project_id !== projectId) canCreate.value = false;
  error.value = "";
  resultError.value = "";
  resultNotice.value = "";
  selectedSlideId.value = undefined;
  saveError.value = "";
  titleError.value = "";
  editorReady.value = false;
  closePicker();
  frameSelection = undefined;
  if (!itemId) focused.value = false;
  inserting.value = false;
  refreshing.value = false;
  loading.value = true;
  try {
    const [project, materials, deck] = await Promise.all([
      api<Project>(`/projects/${projectId}`),
      api<DocumentSummary[]>(`/documents?project_id=${projectId}&include_content=false`),
      itemId ? api<Document>(`/documents/${itemId}`) : undefined,
    ]);
    if (viewGeneration !== generation) return;
    canCreate.value = project.role === "owner" || project.role === "editor";
    documents.value = materials;
    if (deck && (deck.project_id !== projectId || deck.kind !== "deck")) {
      throw new Error("请从当前项目的研究材料中打开演示稿。");
    }
    draft.value = undefined;
    current.value = deck;
    title.value = deck?.title ?? "";
    if (deck) {
      editorTimer = setTimeout(() => {
        error.value = "幻灯片编辑器加载超时，请重新加载编辑器。";
      }, 15000);
    }
  } catch (reason) {
    if (viewGeneration === generation) error.value = errorText(reason);
  } finally {
    if (viewGeneration === generation) loading.value = false;
  }
  if (
    pendingTitleFocus &&
    pendingTitleFocus === itemId &&
    current.value?.id === itemId &&
    canEdit.value
  ) {
    await nextTick();
    if (viewGeneration === generation && pendingTitleFocus === itemId) {
      titleInput.value?.focus({ preventScroll: true });
      titleInput.value?.select();
      pendingTitleFocus = undefined;
    }
  }
}

function send(message: object) {
  frame.value?.contentWindow?.postMessage(
    { channel: "research-workbench/slides", ...message },
    location.origin,
  );
}

function onMessage(event: MessageEvent) {
  if (
    event.origin !== location.origin ||
    event.source !== frame.value?.contentWindow
  )
    return;
  const message = event.data;
  const deck = current.value;
  if (
    loading.value ||
    restoring.value ||
    !deck ||
    message?.channel !== "research-workbench/slides"
  )
    return;
  if (message.type === "ready") {
    send({
      type: "load",
      title: title.value.trim() || draft.value?.title.trim() || deck.title,
      content: draft.value?.content ?? deck.content,
      canEdit: canEdit.value,
    });
  } else if (message.type === "loaded") {
    clearTimeout(editorTimer);
    error.value = "";
    editorReady.value = true;
    selectedSlideId.value = message.slideId;
    const desired = title.value.trim();
    draft.value = { title: title.value, content: message.content };
    if (desired && desired !== message.title) {
      send({ type: "set-title", title: desired });
    }
    void refreshResults();
  } else if (
    message.type === "preview-refreshed" &&
    !canEdit.value &&
    editorReady.value
  ) {
    draft.value = { title: message.title, content: message.content };
  } else if (message.type === "changed" && canEdit.value && editorReady.value) {
    const nextTitle = message.titleChanged ? message.title : title.value;
    if (message.titleChanged) {
      title.value = message.title;
      titleError.value = "";
    }
    draft.value = { title: nextTitle, content: message.content };
    dirty.value = true;
    clearTimeout(saveTimer);
    if (!saveError.value && nextTitle.trim()) saveTimer = setTimeout(() => void save(), 800);
  } else if (message.type === "active-slide") {
    selectedSlideId.value = message.slideId;
  } else if (message.type === "save" && canEdit.value) {
    void save();
  } else if (message.type === "error") {
    clearTimeout(editorTimer);
    error.value = message.message;
  }
}

function onTitleInput() {
  if (!canEdit.value || loading.value || restoring.value || !current.value) return;
  dirty.value = true;
  const baseContent = draft.value?.content ?? (current.value.content as DeckContent);
  draft.value = { title: title.value, content: baseContent };
  const trimmed = title.value.trim();
  clearTimeout(saveTimer);
  if (!trimmed) return;
  titleError.value = "";
  if (editorReady.value) send({ type: "set-title", title: trimmed });
  if (!saveError.value) saveTimer = setTimeout(() => void save(), 800);
}

function commitTitle(event: KeyboardEvent) {
  if (event.isComposing) return;
  event.preventDefault();
  if (!canEdit.value || loading.value || restoring.value) return;
  if (titleBlank.value) {
    titleError.value = "标题不能为空，请输入标题后再保存。";
    return;
  }
  titleInput.value?.blur();
  if (dirty.value) void save();
}

function save() {
  clearTimeout(saveTimer);
  if (inFlightSave) return inFlightSave;
  if (restoring.value) return Promise.resolve();
  if (titleBlank.value) {
    titleError.value = "标题不能为空，请输入标题后再保存。";
    titleInput.value?.focus();
    return Promise.resolve();
  }
  if (!dirty.value || !draft.value || !current.value || !canEdit.value)
    return Promise.resolve();
  inFlightSave = saveDrafts().finally(() => {
    inFlightSave = undefined;
    saving.value = false;
  });
  return inFlightSave;
}

async function saveDrafts() {
  const generation = viewGeneration;
  saving.value = true;
  saveError.value = "";
  titleError.value = "";
  while (dirty.value && draft.value && current.value) {
    const snapshot = draft.value;
    const trimmedTitle = snapshot.title.trim();
    if (!trimmedTitle) {
      titleError.value = "标题不能为空，请输入标题后再保存。";
      return;
    }
    const deck = current.value;
    try {
      const saved = await put<Document>(`/documents/${deck.id}`, {
        ...snapshot,
        title: trimmedTitle,
        version: deck.version,
      });
      if (generation !== viewGeneration) return;
      current.value = saved;
      documents.value = documents.value.map((item) =>
        item.id === saved.id ? saved : item,
      );
      dirty.value = draft.value !== snapshot;
      if (!dirty.value) {
        title.value = saved.title;
      }
    } catch (reason) {
      if (generation !== viewGeneration) return;
      saveError.value =
        reason instanceof ApiError && reason.status === 409
          ? "演示稿已有更新版本。请通过编辑器导出 PPTIST 保留当前修改，再刷新页面读取新版本。"
          : errorText(reason);
      return;
    }
  }
}

async function restoreVersion(sourceVersion: number) {
  const deck = current.value;
  if (!deck || saving.value || inFlightSave || restoring.value || creating.value || loading.value || !canEdit.value) return;
  if (dirty.value && !window.confirm("恢复版本将替换当前未保存的修改。是否继续？")) return;
  const generation = ++viewGeneration;
  refreshing.value = false;
  restoring.value = true;
  restoreError.value = "";
  clearTimeout(saveTimer);
  closePicker();
  try {
    const restored = await post<Document>(`/documents/${deck.id}/restore`, {
      source_version: sourceVersion,
      version: deck.version,
    });
    if (generation !== viewGeneration) return;
    current.value = restored;
    draft.value = { title: restored.title, content: restored.content };
    title.value = restored.title;
    titleError.value = "";
    documents.value = documents.value.map((entry) => entry.id === restored.id ? restored : entry);
    dirty.value = false;
    saveError.value = "";
    historyOpen.value = false;
    reloadEditor();
  } catch (reason) {
    if (generation !== viewGeneration) return;
    restoreError.value = reason instanceof ApiError && reason.status === 409
      ? "演示稿已有更新版本，当前草稿已保留。可关闭历史面板，导出 PPTIST 保留修改后重新载入。"
      : errorText(reason);
    // A failed restore leaves the draft available for an explicit save or export.
    saveError.value = restoreError.value;
  } finally {
    if (generation === viewGeneration) restoring.value = false;
  }
}

async function leaveDeck() {
  if (restoring.value) return false;
  if (commentsPanel.value?.hasDraft && !confirm("评论尚未提交，离开将丢弃评论草稿。继续？")) return false;
  if (!dirty.value) return true;
  await save();
  return !dirty.value || window.confirm("当前演示稿有未保存的修改。确定离开？");
}

function switchMaterial(id: string) {
  const material = documents.value.find((entry) => entry.id === id);
  if (material && id !== props.itemId)
    return router.push(materialPath(props.projectId, id, material.kind));
}

async function createDeck() {
  if (creating.value) return;
  creating.value = true;
  const generation = viewGeneration;
  try {
    const deck = await post<Document>("/documents", {
      project_id: props.projectId,
      title: "未命名演示稿",
      kind: "deck",
      content: {},
    });
    if (viewGeneration === generation) {
      documents.value = [deck, ...documents.value];
      pendingTitleFocus = deck.id;
      await router.push(deckPath(deck.id));
    }
  } catch (reason) {
    if (viewGeneration === generation) error.value = errorText(reason);
  } finally {
    creating.value = false;
  }
}

const insertionAnchor: EditorAnchor = {
  getBoundingClientRect() {
    const outer = frame.value?.getBoundingClientRect();
    return outer
      ? new DOMRect(
          outer.left + frameAnchor.left,
          outer.top + frameAnchor.top,
          frameAnchor.width,
          frameAnchor.height,
        )
      : new DOMRect();
  },
};
function closePicker() {
  insertionRequest++;
  activePicker.value = undefined;
  inserting.value = false;
}
function openPicker(kind: "reference" | "result") {
  if (!editorReady.value || !frame.value?.contentDocument) return;
  insertionRequest++;
  inserting.value = false;
  const document = frame.value.contentDocument;
  const selection = frame.value.contentWindow?.getSelection();
  frameSelection = selection?.rangeCount
    ? selection.getRangeAt(0).cloneRange()
    : undefined;
  const focusedText = document.querySelector(".ProseMirror-focused");
  if (
    frameSelection &&
    focusedText?.contains(frameSelection.commonAncestorContainer)
  ) {
    const caret = frameSelection.cloneRange();
    caret.collapse(false);
    frameAnchor = caret.getBoundingClientRect();
  } else {
    const element = document.querySelector(
      ".operate:not(:empty), .mobile-operate:has(.operate-border-line)",
    );
    const canvas = document.querySelector(
      ".viewport-wrapper, .mobile-preview .thumbnail-item",
    );
    const bounds = (element || canvas)?.getBoundingClientRect();
    frameAnchor = bounds
      ? new DOMRect(
          bounds.left + (element ? 0 : 24),
          bounds.top + (element ? 0 : 24),
          1,
          20,
        )
      : new DOMRect(24, 100, 1, 20);
  }
  resultError.value = "";
  activePicker.value = kind;
}
function restoreEditorFocus() {
  if (loading.value || !editorReady.value) return;
  frame.value?.contentWindow?.focus();
  if (frameSelection?.startContainer.isConnected) {
    const selection = frame.value?.contentWindow?.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(frameSelection);
  }
  frameSelection = undefined;
}

async function insertResult(choice: ResultChoice) {
  if (!editorReady.value || inserting.value) return;
  const generation = viewGeneration;
  const request = insertionRequest;
  const resultId = choice.result.id;
  const fixedRevision = choice.revision;
  inserting.value = true;
  resultError.value = "";
  try {
    const query = fixedRevision === null ? "" : `?revision=${fixedRevision}`;
    const result = await api<Result>(`/results/${resultId}${query}`);
    const mapping = choice.mode === 'native-chart' ? resultNativeChart(result, fixedRevision) : undefined;
    const image = mapping?.chart ? undefined : await snapshotResult(result, fixedRevision);
    if (
      generation !== viewGeneration ||
      request !== insertionRequest ||
      activePicker.value !== "result"
    )
      return;
    frameSelection = undefined;
    if (mapping?.chart) send({ type: "insert-chart", chart: mapping.chart });
    else send({ type: "insert", image });
    resultNotice.value = mapping?.reason || '';
    activePicker.value = undefined;
  } catch (reason) {
    if (generation === viewGeneration && request === insertionRequest)
      resultError.value = errorText(reason);
  } finally {
    if (generation === viewGeneration && request === insertionRequest)
      inserting.value = false;
  }
}

const liveRevisions = computed(() => {
  const revisions = new Map<string, number>();
  for (const slide of draft.value?.content.slides || []) {
    for (const element of slide.elements) {
      const reference = element.result_reference;
      if (reference?.revision !== null) continue;
      const displayed = revisions.get(reference.result_id) ?? Infinity;
      revisions.set(
        reference.result_id,
        Math.min(displayed, reference.rendered_revision),
      );
    }
  }
  return revisions;
});

async function refreshResults() {
  if (!editorReady.value || refreshing.value || restoring.value || !liveRevisions.value.size)
    return;
  const revisions = liveRevisions.value;
  const generation = viewGeneration;
  refreshing.value = true;
  resultError.value = "";
  try {
    const references = (draft.value?.content.slides || []).flatMap(slide => slide.elements)
      .filter(element => element.result_reference?.revision === null);
    const updates = await Promise.allSettled([...revisions].map(async ([id, renderedRevision]) => {
      const result = await api<Result>(`/results/${encodeURIComponent(id)}`);
      if (result.revision <= renderedRevision) return undefined;
      const uses = references.filter(element => element.result_reference?.result_id === id);
      const mapping = uses.some(element => element.type === 'chart') ? resultNativeChart(result, null) : undefined;
      const image = !mapping?.chart || uses.some(element => element.type === 'image') ? await snapshotResult(result, null) : undefined;
      return { image, chart: mapping?.chart, notice: mapping?.reason };
    }));
    if (generation !== viewGeneration) return;
    const completed = updates.flatMap(update => update.status === 'fulfilled' && update.value ? [update.value] : []);
    send({ type: "refresh", images: completed.flatMap(update => update.image ? [update.image] : []), charts: completed.flatMap(update => update.chart ? [update.chart] : []) });
    const notices = completed.flatMap(update => update.notice ? [update.notice] : []);
    if (notices.length) resultNotice.value = [...new Set(notices)].join(' ');
    if (updates.some(update => update.status === 'rejected')) resultError.value = "部分结果图表刷新失败，已保留其当前版本。";
  } catch (reason) {
    if (generation === viewGeneration) resultError.value = errorText(reason);
  } finally {
    if (generation === viewGeneration) refreshing.value = false;
  }
}

async function ensureSaved() {
  await save();
  return !dirty.value && current.value ? current.value : undefined;
}
function selectSlide(slideId: string) {
  if (!draft.value?.content.slides?.some(slide => slide.id === slideId)) return false;
  send({ type: 'select-slide', slideId });
  return true;
}
defineExpose({ ensureSaved, selectedSlideId, selectSlide });

function insertReference(citation: CitationSnapshot) {
  if (!canEdit.value || !editorReady.value) return;
  frameSelection = undefined;
  send({ type: "insert-reference", citation });
  activePicker.value = undefined;
}
function reloadEditor() {
  if (current.value?.id !== props.itemId) {
    void load();
    return;
  }
  clearTimeout(editorTimer);
  editorReady.value = false;
  error.value = "";
  frameVersion.value++;
  editorTimer = setTimeout(() => {
    error.value = "幻灯片编辑器加载超时，请重新加载编辑器。";
  }, 15000);
}
function escapeFocus(event: KeyboardEvent) {
  if (!event.defaultPrevented && (event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "s") {
    event.preventDefault();
    if (canEdit.value) void save();
    return;
  }
  if (!event.defaultPrevented && event.key === "Escape" && !activePicker.value)
    focused.value = false;
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (!dirty.value && !commentsPanel.value?.hasDraft) return;
  event.preventDefault();
  event.returnValue = "";
}

onBeforeRouteLeave(leaveDeck);
onBeforeRouteUpdate((to, from) => {
  if (
    to.params.projectId !== from.params.projectId ||
    to.params.itemId !== from.params.itemId
  )
    return leaveDeck();
});
watch(() => [props.projectId, props.itemId], load, { immediate: true });
onMounted(() => {
  window.addEventListener("message", onMessage);
  window.addEventListener("keydown", escapeFocus);
  window.addEventListener("beforeunload", beforeUnload);
  refreshTimer = setInterval(() => {
    if (!document.hidden) void refreshResults();
  }, 30000);
});
onBeforeUnmount(() => {
  viewGeneration++;
  clearTimeout(saveTimer);
  clearTimeout(editorTimer);
  clearInterval(refreshTimer);
  window.removeEventListener("message", onMessage);
  window.removeEventListener("keydown", escapeFocus);
  window.removeEventListener("beforeunload", beforeUnload);
});
</script>

<template>
  <section
    :class="[
      'editor-workspace',
      'slides-workspace',
      { 'is-editing': itemId, 'is-focused': focused, 'with-comments': commentsOpen },
    ]"
  >
    <div class="document-main slides-main">
      <p v-if="error && !current" class="error" role="alert">{{ error }}</p>
      <RouterLink v-if="!itemId" :to="`/projects/${projectId}/materials`" class="button">
        <ArrowLeft :size="16" />研究材料
      </RouterLink>
      <template v-if="itemId">
        <nav class="deck-navigation" aria-label="演示稿导航">
          <RouterLink :to="`/projects/${projectId}/materials`" class="button"
            ><ArrowLeft :size="16" />研究材料</RouterLink
          >
          <AppSelect
            class="deck-switch"
            :model-value="itemId"
            :options="materialOptions"
            aria-label="切换研究材料"
            @update:model-value="switchMaterial"
          />
          <button
            type="button"
            class="focus-toggle"
            :aria-pressed="focused"
            @click="focused = !focused"
          >
            <component :is="focused ? Minimize2 : Maximize2" :size="16" />{{
              focused ? "退出专注" : "专注编辑"
            }}
          </button>
          <button
            v-if="canCreate"
            :disabled="creating || loading"
            @click="createDeck"
          >
            <Plus :size="16" />新建演示稿
          </button>
        </nav>
        <p v-if="current?.archived_at" class="muted" role="status">
          材料已归档。<RouterLink :to="`/projects/${projectId}/materials?archived=1`">查看归档材料</RouterLink>
        </p>
        <header class="document-header slides-header">
          <input
            ref="titleInput"
            v-model="title"
            class="document-title-input slides-title-input"
            aria-label="演示稿标题"
            :placeholder="loading ? '正在打开演示稿…' : '输入演示稿标题'"
            maxlength="300"
            :title="canEdit ? '点击修改标题' : undefined"
            :readonly="!canEdit || restoring || loading"
            @input="onTitleInput"
            @keydown.enter="commitTitle"
          />
          <RouterLink v-if="sourceDocument" class="source-document"
            :to="materialPath(projectId, sourceDocument.id, 'doc')">
            来源：{{ sourceDocument.title }} · v{{ sourceDocument.version }}
          </RouterLink>
          <span class="save-state" aria-live="polite">
            {{
              !canEdit
                ? "只读"
                : saving
                  ? "保存中…"
                  : titleBlank
                    ? "标题不能为空"
                    : dirty
                      ? "有未保存修改"
                      : "已保存"
            }}
          </span>
          <button
            v-if="canEdit"
            type="button"
            class="primary"
            :disabled="!dirty || saving || restoring || titleBlank"
            @click="save"
          >
            <Save :size="16" />保存
          </button>
          <button
            type="button"
            class="button"
            :disabled="!editorReady"
            @click="send({ type: 'export' })"
          >
            <Download :size="16" />导出 PPTX
          </button>
          <button type="button" :disabled="!current || loading || restoring" @click="restoreError = ''; historyOpen = true">
            <History :size="16" />历史
          </button>
          <button type="button" :disabled="!editorReady || loading || restoring" :aria-expanded="commentsOpen" @click="openComments">
            <MessageSquare :size="16" />评论
          </button>
        </header>
        <p v-if="commentNotice" class="muted" role="status">{{ commentNotice }}</p>
        <div
          v-if="canEdit || liveRevisions.size || loading"
          class="editor-toolbar"
          role="toolbar"
          aria-label="结果图表"
        >
          <button
            type="button"
            :disabled="!editorReady"
            v-if="canEdit"
            :aria-expanded="activePicker === 'result'"
            @pointerdown.prevent
            @click="openPicker('result')"
          >
            <ChartNoAxesCombined :size="17" />插入结果
          </button>
          <button
            v-if="canEdit"
            type="button"
            :disabled="!editorReady"
            :aria-expanded="activePicker === 'reference'"
            @pointerdown.prevent
            @click="openPicker('reference')"
          >
            <BookOpen :size="17" />插入文献
          </button>
          <button
            v-if="liveRevisions.size"
            type="button"
            :disabled="!editorReady || refreshing"
            @click="refreshResults"
          >
            <RefreshCw :size="16" />{{
              refreshing ? "刷新中…" : "刷新最新结果"
            }}
          </button>
        </div>
        <p v-if="titleError || saveError" class="error" role="alert">{{ titleError || saveError }}</p>
        <p v-if="resultNotice" class="muted" role="status">{{ resultNotice }}</p>
        <p v-if="resultError" class="error" role="alert">{{ resultError }}</p>
        <EditorPopover
          :open="Boolean(activePicker)"
          :anchor="insertionAnchor"
          :title="activePicker === 'result' ? '插入实验结果' : '插入文献来源'"
          @close="closePicker"
          @restore-focus="restoreEditorFocus"
        >
          <ReferencePicker
            v-if="activePicker === 'reference'"
            :project-id="projectId"
            @insert="insertReference"
          />
          <ResultPicker
            allow-native-chart
            v-if="activePicker === 'result'"
            :project-id="projectId"
            :busy="inserting"
            :error="resultError"
            @insert="insertResult"
          />
        </EditorPopover>
        <div class="slide-stage" :aria-busy="!editorReady && !error">
          <div
            v-if="!editorReady || error"
            class="editor-loading"
            :role="error ? 'alert' : 'status'"
          >
            <p>{{ error || "正在加载幻灯片编辑器…" }}</p>
            <button v-if="error" type="button" @click="reloadEditor">
              <RefreshCw :size="16" />重新加载编辑器
            </button>
          </div>
          <iframe
            v-if="current"
            ref="frame"
            :key="`${current.id}-${frameVersion}`"
            class="slide-frame"
            title="幻灯片编辑器"
            src="/slide-editor/?mode=workbench"
            :allowfullscreen="true"
            sandbox="allow-scripts allow-same-origin allow-downloads allow-popups"
          />
        </div>
      </template>
    </div>
    <MaterialComments v-if="current && current.id === itemId" :key="current.id" ref="commentsPanel" :open="commentsOpen" @open-request="commentsOpen = true"
      :document-id="current.id" :version="current.version" kind="deck" :readonly="!canEdit" :selection="commentSelection"
      @close="commentsOpen = false" @clear-selection="commentSelection = undefined" @navigate-anchor="navigateComment" />
    <HistoryPanel v-if="current && current.id === itemId" v-model:open="historyOpen"
      :document-id="current.id" :current-version="current.version" :can-edit="canEdit"
      :busy="saving || restoring" :restore-error="restoreError" @restore="restoreVersion" />
  </section>
</template>

<style scoped>
.source-document {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: var(--muted);
}
.slides-workspace {
  display: block;
  min-width: 0;
  background: #fff;
}
.slides-workspace.is-editing {
  height: calc(100dvh - var(--workspace-header-height, 52px));
  min-height: 0;
}
.slides-workspace.is-focused {
  position: fixed;
  inset: 0;
  z-index: 100;
  height: 100dvh;
}
.slides-workspace.with-comments { display: flex; flex-direction: row; }
.slides-workspace :deep(.material-comments:not(.comments-drawer)) { flex: 0 0 340px; height: 100%; }
.slides-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-width: 0;
  min-height: 0;
  padding: 0;
}
.deck-navigation {
  display: flex;
  align-items: center;
  gap: var(--control-gap);
  padding: var(--space-2) var(--page-padding-x);
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}
.deck-navigation :deep(.deck-switch) {
  min-width: 0;
  max-width: 280px;
  flex: 1;
}
.focus-toggle {
  margin-left: auto;
}
.slides-header {
  flex-wrap: wrap;
  padding: var(--space-2) var(--page-padding-x);
  gap: var(--control-gap);
  margin: 0;
  flex-shrink: 0;
}
.slides-title-input {
  flex: 1;
  min-width: 12ch;
  min-height: 34px;
  padding: 3px 0;
  font-size: 16px;
}
.save-state {
  color: var(--muted);
  font-size: 12px;
}
.editor-toolbar {
  min-height: 41px;
  flex-shrink: 0;
  border-width: 1px 0;
  border-radius: 0;
  padding: var(--space-1) var(--page-padding-x);
}
.slide-stage {
  position: relative;
  flex: 1;
  min-height: 0;
}
.slide-frame {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
}
.editor-loading {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--control-gap);
  background: #f7f8fa;
  color: var(--muted);
}
.editor-loading p {
  margin: 0;
}
.slides-main > .error {
  flex-shrink: 0;
  margin: var(--space-2) var(--page-padding-x);
}
@media (max-width: 700px) {
  .deck-navigation {
    flex-wrap: wrap;
    gap: var(--space-2);
  }
  .deck-navigation :deep(.deck-switch) {
    order: 3;
    max-width: none;
    flex-basis: 100%;
  }
  .deck-navigation > button:last-child {
    display: none;
  }
  .slides-title-input {
    flex-basis: 100%;
  }
}
</style>
