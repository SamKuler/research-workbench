<script setup lang="ts">
import {
  ref,
  shallowRef,
  watch,
  onBeforeUnmount,
  onMounted,
  inject,
  computed,
  triggerRef,
  nextTick,
} from "vue";
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from "vue-router";
import { Editor, EditorContent } from "@tiptap/vue-3";
import type { SelectionBookmark } from "@tiptap/pm/state";
import { closeHistory } from "@tiptap/pm/history";
import { ArrowLeft, History, MessageSquare, Plus, Save } from "lucide-vue-next";
import DocumentTools from "../components/DocumentTools.vue";
import DocumentTransfer from "../components/DocumentTransfer.vue";
import MaterialComments, { type CommentAnchor } from "../components/MaterialComments.vue";
import { createDocumentExtensions } from "../extensions/documentExtensions";
import { bibliographyNodes, documentCitations } from "../lib/citations";
import { findDocumentText } from "../lib/documentSearch";
import AppSelect from "../components/ui/AppSelect.vue";
import EditorPopover, {
  type EditorAnchor,
} from "../components/EditorPopover.vue";
import ResultPicker, {
  type ResultChoice,
} from "../components/ResultPicker.vue";
import PageLoading from "../components/PageLoading.vue";
import HistoryPanel from "../components/HistoryPanel.vue";
import ReferencePicker, {
  type CitationSnapshot,
} from "../components/ReferencePicker.vue";
import { api, post, put, ApiError } from "../lib/api";
import { accountKey, projectRoleKey, canEditProject } from "../lib/access";
import { materialPath, materialKindLabel } from "../lib/materials";
import type { Document, DocumentSummary, Artifact } from "../lib/types";
import { createAutosaveQueue } from "../lib/autosaveQueue";
import {
  readDocumentDrafts, writeDocumentDraft, deleteDocumentDraft,
  retireRecoveredDraft, type DocumentDraft,
} from "../lib/documentDrafts";
const props = defineProps<{ projectId: string; itemId?: string }>(),
  router = useRouter(),
  route = useRoute();
const docs = ref<DocumentSummary[]>([]),
  current = ref<Document>(),
  title = ref(""),
  dirty = ref(false),
  saving = ref(false),
  saveConflict = ref(false),
  savedCopyId = ref<string>(),
  creating = ref(false),
  loading = ref(false),
  error = ref(""),
  titleError = ref(""),
  message = ref(""),
  listLoading = ref(true),
  activePicker = ref<"reference" | "result">();
const titleBlank = computed(() => !title.value.trim());
const account = inject(accountKey);
const role = inject(projectRoleKey),
  canCreate = computed(() => canEditProject(role?.value)),
  canEdit = computed(() => canCreate.value && !current.value?.archived_at);
const materialOptions = computed(() => {
  const materials = current.value && !docs.value.some((entry) => entry.id === current.value?.id)
    ? [current.value, ...docs.value]
    : docs.value;
  return materials.map((material) => ({
    value: material.id,
    label: `${materialKindLabel(material.kind)} · ${material.title}`,
  }));
});
const historyOpen = ref(false);
const documentTools = ref<InstanceType<typeof DocumentTools>>();
const commentsPanel = ref<InstanceType<typeof MaterialComments>>();
const commentsOpen = ref(false);
const commentSelection = ref<CommentAnchor>();
const commentNotice = ref('');
const uploadInput = ref<HTMLInputElement>();
const draftContent = computed(() => editor.value?.getJSON() ?? current.value?.content ?? {});
async function openComments() {
  if (commentsOpen.value) { commentsOpen.value = false; return; }
  commentNotice.value = '';
  const destination = editor.value;
  const selected = destination?.state.selection;
  const quote = destination && selected && !selected.empty
    ? destination.state.doc.textBetween(selected.from, selected.to, '\n') : '';
  const saved = await ensureSaved();
  if (!saved) { if (!titleError.value) error.value ||= '请先保存文档，再添加评论。'; return; }
  if (!commentsPanel.value?.hasDraft) commentSelection.value = quote.trim() ? { kind: 'text', quote } : undefined;
  commentsOpen.value = true;
}
function navigateComment(anchor: CommentAnchor, version: number) {
  if (!current.value || !editor.value) return;
  if (dirty.value || version !== current.value.version) {
    commentNotice.value = `这条评论引用已保存的 v${version}，可在历史记录中查看。`;
    historyOpen.value = true;
    return;
  }
  if (anchor.kind !== 'text') return;
  const matches = findDocumentText(editor.value.state.doc, anchor.quote, true);
  if (matches.length !== 1) {
    commentNotice.value = matches.length ? '引用文字出现多次，请按评论中的引文定位。' : '请按评论中的引文定位对应段落。';
    return;
  }
  editor.value.chain().focus().setTextSelection(matches[0]!).scrollIntoView().run();
  commentNotice.value = '';
}
async function importedDocument(doc: Document) {
  await loadList();
  if (doc.project_id === props.projectId) await router.push(materialPath(doc.project_id, doc.id, doc.kind));
}
watch(() => props.itemId, () => { commentsOpen.value = false; commentSelection.value = undefined; commentNotice.value = ''; });
const restoring = ref(false);
const restoreError = ref("");
const recoveryDrafts = shallowRef<DocumentDraft[]>([]);
const draftError = ref("");
const saveFailed = ref(false);
let editCounter = 0;
let autosave: ReturnType<typeof createAutosaveQueue> | undefined;
let draftScope: Pick<DocumentDraft, "accountId" | "projectId" | "documentId" | "sessionId"> | undefined;
let recoveredDraft: DocumentDraft | undefined;
let draftBaseVersion = 0;
let draftWrites: Promise<unknown> = Promise.resolve();

function draftOperation(operation: () => Promise<unknown>) {
  const session = documentSession;
  draftWrites = draftWrites.then(operation).then(() => {
    if (session === documentSession) draftError.value = "";
  }, () => {
    if (session === documentSession) draftError.value = "本地草稿保存失败，请保存到服务器后再关闭。";
  });
  return draftWrites;
}
function captureDraft(): DocumentDraft | undefined {
  if (!draftScope || !current.value || !editor.value) return;
  return {
    ...draftScope, baseVersion: draftBaseVersion,
    title: title.value, content: editor.value.getJSON(),
    revision: editCounter, updatedAt: Date.now(),
  };
}
function persistDraft() {
  const draft = captureDraft();
  if (draft && dirty.value) void draftOperation(() => writeDocumentDraft(draft));
}
function startAutosave() {
  autosave?.cancel();
  autosave = createAutosaveQueue({
    save: saveSnapshot,
    hasChanges: () => dirty.value,
  });
}
function markChanged() {
  dirty.value = true;
  editCounter++;
  persistDraft();
  if (titleBlank.value) {
    autosave?.cancel();
    autosave = undefined;
  } else {
    titleError.value = "";
    if (!autosave && !saveConflict.value && !saveFailed.value) startAutosave();
    autosave?.changed();
  }
}
function commitTitle(event: KeyboardEvent) {
  if (event.isComposing) return;
  event.preventDefault();
  if (!canEdit.value || restoring.value) return;
  if (titleBlank.value) {
    titleError.value = "标题不能为空，请输入标题后再保存。";
    return;
  }
  titleInput.value?.blur();
  if (dirty.value) void save();
}
const editor = shallowRef<Editor>();
const titleInput = ref<HTMLInputElement>();
let pendingTitleFocus = route.query.new === "1" ? props.itemId : undefined;
let documentSession = 0;
let disposed = false;
let insertionSelection: SelectionBookmark | undefined;
let confirmedCreation: { id: string; edit: number } | undefined;

function startEditor(doc: Document) {
  return new Editor({
    extensions: createDocumentExtensions({
      editable: canEdit.value,
      onMathClick: (kind, pos) => documentTools.value?.openMath(kind, pos),
    }),
    content: doc.content,
    editable: canEdit.value,
    onTransaction: ({ transaction }) => {
      if (insertionSelection && transaction.docChanged)
        insertionSelection = insertionSelection.map(transaction.mapping);
      triggerRef(editor);
    },
    onUpdate: ({ transaction }) => {
      if (transaction.docChanged) {
        markChanged();
        message.value = "";
      }
    },
  });
}

let listRequest = 0;
async function loadList() {
  const request = ++listRequest;
  const projectId = props.projectId;
  listLoading.value = true;
  docs.value = [];
  try {
    const list = await api<DocumentSummary[]>(
      `/documents?project_id=${projectId}&include_content=false`,
    );
    if (!disposed && request === listRequest) docs.value = list;
  } catch (reason: any) {
    if (!disposed && request === listRequest) error.value = reason.message;
  } finally {
    if (!disposed && request === listRequest) listLoading.value = false;
  }
}

async function loadDoc() {
  autosave?.cancel();
  const session = ++documentSession;
  draftScope = undefined;
  recoveredDraft = undefined;
  recoveryDrafts.value = [];
  draftError.value = "";
  saveFailed.value = false;
  const accountId = account?.value;
  historyOpen.value = false;
  restoring.value = false;
  restoreError.value = "";
  const id = props.itemId;
  if (pendingTitleFocus !== id) pendingTitleFocus = undefined;
  editor.value?.setEditable(false, false);
  dirty.value = false;
  saving.value = false;
  saveConflict.value = false;
  savedCopyId.value = undefined;
  activePicker.value = undefined;
  insertionSelection = undefined;
  message.value = "";
  error.value = "";
  titleError.value = "";
  loading.value = Boolean(id);
  if (!id) {
    editor.value?.destroy();
    editor.value = undefined;
    current.value = undefined;
    title.value = "";
    return;
  }

  try {
    const doc = await api<Document>(`/documents/${id}`);
    if (session !== documentSession) return;
    if (doc.project_id !== props.projectId || doc.kind !== "doc")
      throw new Error("文档不属于当前项目");
    editor.value?.destroy();
    current.value = doc;
    draftBaseVersion = doc.version;
    editor.value = startEditor(doc);
    title.value = doc.title;
    if (accountId) {
      draftScope = { accountId, projectId: doc.project_id, documentId: doc.id, sessionId: crypto.randomUUID() };
      try {
        await draftWrites;
        const drafts = await readDocumentDrafts(accountId, doc.project_id, doc.id);
        if (session !== documentSession) return;
        recoveryDrafts.value = drafts;
      } catch {
        if (session === documentSession) draftError.value = "本地草稿读取失败。";
      }
    }
    if (session === documentSession) startAutosave();
  } catch (e: any) {
    if (session === documentSession) {
      error.value = e.message;
      editor.value?.destroy();
      editor.value = undefined;
      current.value = undefined;
    }
  } finally {
    if (session === documentSession) loading.value = false;
  }
  if (
    pendingTitleFocus &&
    pendingTitleFocus === id &&
    current.value?.id === id &&
    canEdit.value
  ) {
    await nextTick();
    if (session === documentSession && pendingTitleFocus === id) {
      titleInput.value?.focus({ preventScroll: true });
      titleInput.value?.select();
      pendingTitleFocus = undefined;
    }
  }
}

watch(() => [props.projectId, props.itemId, account?.value], loadDoc, {
  immediate: true,
  flush: "sync",
});
watch(() => props.projectId, loadList, { immediate: true });
watch(canEdit, (editable) =>
  editor.value?.setEditable(editable && !loading.value && !restoring.value, false),
);

function canLeave() {
  if (restoring.value) return false;
  if (commentsPanel.value?.hasDraft && !confirm("评论尚未提交，离开将丢弃评论草稿。继续？")) return false;
  return !dirty.value || confirm("当前文档尚未保存，是否离开？");
}

function selectDoc(id: string) {
  if (id !== props.itemId) {
    return router.push(materialPath(props.projectId, id, "doc"));
  }
}

function switchMaterial(id: string) {
  const material = docs.value.find((entry) => entry.id === id);
  if (material && id !== props.itemId)
    return router.push(materialPath(props.projectId, id, material.kind));
}

async function createDoc() {
  if (creating.value || !canLeave()) return;
  const session = documentSession;
  const edit = editCounter;
  creating.value = true;
  try {
    const doc = await post<Document>("/documents", {
      project_id: props.projectId,
      title: "未命名研究文档",
      kind: "doc",
    });
    if (disposed) return;
    if (doc.project_id === props.projectId) docs.value.unshift(doc);
    if (session !== documentSession) return;
    pendingTitleFocus = doc.id;
    confirmedCreation = { id: doc.id, edit };
    try {
      await selectDoc(doc.id);
    } finally {
      confirmedCreation = undefined;
    }
  } catch (e: any) {
    if (session === documentSession) error.value = e.message;
  } finally {
    creating.value = false;
  }
}

async function ensureSaved(): Promise<Document | undefined> {
  const session = documentSession;
  if (!current.value || loading.value || restoring.value || saveConflict.value) return;
  if (titleBlank.value) {
    titleError.value = "标题不能为空，请输入标题后再保存。";
    titleInput.value?.focus();
    return;
  }
  if (!dirty.value) return current.value;
  if (!canEdit.value) return;
  if (!autosave) startAutosave();
  do {
    if (!await autosave!.flush(true) || disposed || session !== documentSession) return;
  } while (dirty.value);
  return current.value;
}
defineExpose({ ensureSaved });
async function save() { await ensureSaved(); }

async function saveSnapshot(): Promise<boolean> {
  if (
    !current.value ||
    current.value.id !== props.itemId ||
    !editor.value ||
    loading.value ||
    saving.value ||
    restoring.value ||
    !canEdit.value ||
    saveConflict.value
  )
    return false;
  const trimmedTitle = title.value.trim();
  if (!trimmedTitle) {
    titleError.value = "标题不能为空，请输入标题后再保存。";
    return false;
  }
  const session = documentSession;
  const savedCounter = editCounter;
  const savedDraft = captureDraft();
  const recovered = recoveredDraft;
  saving.value = true;
  error.value = "";
  titleError.value = "";
  message.value = "";
  try {
    const doc = await put<Document>(`/documents/${current.value.id}`, {
      title: trimmedTitle,
      content: editor.value.getJSON(),
      version: current.value.version,
    });
    if (disposed || session !== documentSession) return false;
    docs.value = docs.value.map((entry) => (entry.id === doc.id ? doc : entry));
    if (session === documentSession) {
      current.value = doc;
      draftBaseVersion = doc.version;
      saveConflict.value = false;
      saveFailed.value = false;
      dirty.value = editCounter !== savedCounter;
      if (!dirty.value) title.value = doc.title;
      message.value = "已保存";
      if (dirty.value) persistDraft();
      else if (savedDraft) void draftOperation(() => deleteDocumentDraft(savedDraft));
      if (recovered) {
        void draftOperation(() => retireRecoveredDraft(recovered));
        recoveredDraft = undefined;
      }
    }
    return true;
  } catch (e: any) {
    if (session !== documentSession) return false;
    saveFailed.value = true;
    saveConflict.value = e instanceof ApiError && e.status === 409;
    error.value = saveConflict.value
      ? "文档已有更新版本，当前草稿已保留。"
      : `${e.message}。自动保存已暂停，请重试。`;
    return false;
  } finally {
    if (session === documentSession) saving.value = false;
  }
}
async function restoreVersion(sourceVersion: number) {
  const doc = current.value;
  const destination = editor.value;
  if (!doc || !destination || saving.value || restoring.value || creating.value || loading.value || !canEdit.value) return;
  if (dirty.value && !window.confirm("恢复版本将替换当前未保存的修改。是否继续？")) return;
  autosave?.cancel();
  const session = ++documentSession;
  const replacedDraft = captureDraft();
  const recovered = recoveredDraft;
  activePicker.value = undefined;
  insertionSelection = undefined;
  restoring.value = true;
  restoreError.value = "";
  destination.setEditable(false, false);
  try {
    const restored = await post<Document>(`/documents/${doc.id}/restore`, {
      source_version: sourceVersion,
      version: doc.version,
    });
    if (disposed || session !== documentSession) return;
    destination.view.dispatch(closeHistory(destination.state.tr));
    destination.commands.setContent(restored.content, { emitUpdate: false });
    destination.view.dispatch(closeHistory(destination.state.tr));
    current.value = restored;
    draftBaseVersion = restored.version;
    title.value = restored.title;
    docs.value = docs.value.map((entry) => entry.id === restored.id ? restored : entry);
    dirty.value = false;
    saveConflict.value = false;
    saveFailed.value = false;
    if (replacedDraft) void draftOperation(() => deleteDocumentDraft(replacedDraft));
    if (recovered) void draftOperation(() => retireRecoveredDraft(recovered));
    recoveredDraft = undefined;
    savedCopyId.value = undefined;
    error.value = "";
    titleError.value = "";
    message.value = `已恢复为 v${restored.version}`;
    historyOpen.value = false;
  } catch (reason) {
    if (session !== documentSession) return;
    const conflict = reason instanceof ApiError && reason.status === 409;
    restoreError.value = conflict ? "文档已有更新版本，当前草稿已保留。关闭历史面板后可另存为副本或重新载入。" : reason instanceof Error ? reason.message : "恢复失败";
    if (conflict) {
      saveConflict.value = true;
      error.value = "文档已有更新版本，当前草稿已保留。";
    }
  } finally {
    if (session === documentSession) {
      restoring.value = false;
      destination.setEditable(canEdit.value, false);
      saveFailed.value = Boolean(restoreError.value);
      startAutosave();
      if (saveConflict.value || restoreError.value) autosave?.pause();
      else if (dirty.value) autosave?.changed();
    }
  }
}
function recoverDraft(draft: DocumentDraft) {
  if (!canEdit.value || !editor.value || !current.value || saving.value || restoring.value) return;
  if (dirty.value && !confirm("用本地草稿替换当前修改？")) return;
  autosave?.cancel();
  editor.value.view.dispatch(closeHistory(editor.value.state.tr));
  editor.value.commands.setContent(draft.content, { emitUpdate: false });
  editor.value.view.dispatch(closeHistory(editor.value.state.tr));
  title.value = draft.title;
  recoveredDraft = draft;
  draftBaseVersion = draft.baseVersion;
  recoveryDrafts.value = recoveryDrafts.value.filter(entry => entry !== draft);
  saveConflict.value = draft.baseVersion !== current.value.version;
  saveFailed.value = false;
  error.value = saveConflict.value ? `草稿基于 v${draft.baseVersion}，服务器为 v${current.value.version}。请另存副本或重新载入。` : "";
  startAutosave();
  if (saveConflict.value) autosave?.pause();
  markChanged();
}
async function discardDraft(draft: DocumentDraft) {
  if (!confirm("删除这份本地草稿？")) return;
  await draftOperation(() => retireRecoveredDraft(draft));
  if (!draftError.value) recoveryDrafts.value = recoveryDrafts.value.filter(entry => entry !== draft);
}
async function saveConflictCopy(draft?: DocumentDraft) {
  if (
    !current.value ||
    !editor.value ||
    loading.value ||
    saving.value ||
    creating.value ||
    !canCreate.value
  )
    return;
  const session = documentSession;
  const edit = editCounter;
  const copiedDraft = draft || captureDraft();
  const recovered = draft || recoveredDraft;
  const baseTitle = Array.from((draft ? draft.title : title.value).trim() || current.value.title).slice(0, 296).join("");
  const snapshot = {
    project_id: current.value.project_id,
    title: `${baseTitle}（副本）`,
    kind: "doc",
    content: draft?.content || editor.value.getJSON(),
  };
  creating.value = true;
  try {
    const copy = await post<Document>("/documents", snapshot);
    if (disposed) return;
    if (copy.project_id === props.projectId) docs.value.unshift(copy);
    if (session !== documentSession) return;
    savedCopyId.value = copy.id;
    if (draft) {
      await draftOperation(() => retireRecoveredDraft(draft));
      recoveryDrafts.value = recoveryDrafts.value.filter(entry => entry !== draft);
      message.value = "草稿已另存为副本。";
      return;
    }
    if (edit !== editCounter) {
      message.value = "副本已保存，当前文档保留后续修改。";
      return;
    }
    if (copiedDraft) void draftOperation(() => deleteDocumentDraft(copiedDraft));
    if (recovered) void draftOperation(() => retireRecoveredDraft(recovered));
    confirmedCreation = { id: copy.id, edit };
    try {
      await selectDoc(copy.id);
    } finally {
      confirmedCreation = undefined;
    }
  } catch (reason: any) {
    if (session === documentSession) error.value = reason.message;
  } finally {
    creating.value = false;
  }
}
async function reloadConflict() {
  if (
    !window.confirm(
      "打开服务器最新版本？当前修改将保留为本地草稿。",
    )
  )
    return;
  await loadDoc();
}
const insertionAnchor: EditorAnchor = {
  getBoundingClientRect() {
    const destination = editor.value;
    if (!destination) return new DOMRect();
    const position =
      insertionSelection?.resolve(destination.state.doc).head ??
      destination.state.selection.head;
    const coords = destination.view.coordsAtPos(position);
    return new DOMRect(
      coords.left,
      coords.top,
      Math.max(1, coords.right - coords.left),
      coords.bottom - coords.top,
    );
  },
};
function openPicker(kind: "reference" | "result") {
  if (!editor.value || loading.value) return;
  insertionSelection = editor.value.state.selection.getBookmark();
  activePicker.value = kind;
}
function restoreEditorFocus() {
  const destination = editor.value;
  if (!destination || loading.value) return;
  if (insertionSelection) {
    destination.view.dispatch(
      destination.state.tr.setSelection(
        insertionSelection.resolve(destination.state.doc),
      ),
    );
    insertionSelection = undefined;
  }
  destination.commands.focus(undefined, { scrollIntoView: false });
}
function prepareInsertion() {
  if (!canEdit.value || loading.value || !editor.value) return undefined;
  restoreEditorFocus();
  editor.value.view.dispatch(closeHistory(editor.value.state.tr));
  return editor.value;
}
function finishInsertion(destination: Editor) {
  destination.view.dispatch(closeHistory(destination.state.tr));
  activePicker.value = undefined;
}
function insertResult(choice: ResultChoice) {
  const destination = prepareInsertion();
  if (!destination) return;
  destination
    .chain()
    .insertContent([
      {
        type: "experimentResult",
        attrs: { resultId: choice.result.id, revision: choice.revision },
      },
      { type: "paragraph" },
    ])
    .run();
  finishInsertion(destination);
}
function insertReference(citation: CitationSnapshot) {
  const destination = prepareInsertion();
  if (!destination) return;
  destination.chain().insertContent([
    { type: "referenceCitation", attrs: citation },
    { type: "text", text: " " },
  ]).unsetLink().run();
  finishInsertion(destination);
}
function insertBibliography() {
  const destination = editor.value;
  if (!destination || !canEdit.value || restoring.value) return;
  const nodes = bibliographyNodes(destination.getJSON());
  if (!nodes.length) return;
  destination.chain().focus().insertContentAt(destination.state.doc.content.size, nodes).run();
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  if (!file || !editor.value) return;
  const destination = editor.value;
  const session = documentSession;
  try {
    const form = new FormData();
    form.append("project_id", props.projectId);
    form.append("file", file);
    const artifact = await api<Artifact>("/artifacts", {
      method: "POST",
      body: form,
    });
    if (
      session !== documentSession ||
      editor.value !== destination ||
      !canEdit.value
    )
      return;
    destination
      .chain()
      .focus()
      .setImage({ src: artifact.url, alt: artifact.name })
      .run();
  } catch (e: any) {
    if (session === documentSession && editor.value === destination)
      error.value = e.message;
  } finally {
    input.value = "";
  }
}
function pageHidden() {
  if (document.visibilityState === "hidden") persistDraft();
}
function beforeUnload(e: BeforeUnloadEvent) {
  persistDraft();
  if (dirty.value || commentsPanel.value?.hasDraft) {
    e.preventDefault();
    e.returnValue = "";
  }
}
function keyboard(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key === "s") {
    e.preventDefault();
    void save();
  }
}
onMounted(() => {
  window.addEventListener("beforeunload", beforeUnload);
  window.addEventListener("keydown", keyboard);
  document.addEventListener("visibilitychange", pageHidden);
});
onBeforeUnmount(() => {
  persistDraft();
  autosave?.cancel();
  disposed = true;
  documentSession++;
  window.removeEventListener("beforeunload", beforeUnload);
  window.removeEventListener("keydown", keyboard);
  document.removeEventListener("visibilitychange", pageHidden);
  editor.value?.destroy();
  editor.value = undefined;
});
onBeforeRouteUpdate((to, from) => {
  if (
    to.params.itemId === from.params.itemId &&
    to.params.projectId === from.params.projectId
  )
    return true;
  if (
    confirmedCreation?.id === to.params.itemId &&
    confirmedCreation?.edit === editCounter
  )
    return true;
  return canLeave();
});
onBeforeRouteLeave(canLeave);
</script>
<template>
  <section class="editor-workspace documents-workspace" :class="{ 'with-comments': commentsOpen }">
    <div class="document-main">
      <p v-if="titleError || error" class="error" role="alert">
        {{ titleError || error }}
        <button
          v-if="!titleError && error && itemId && !current && !loading"
          type="button"
          @click="loadDoc"
        >
          重新读取
        </button>
      </p>
      <RouterLink v-if="!itemId" :to="`/projects/${projectId}/materials`" class="button">
        <ArrowLeft :size="16" />研究材料
      </RouterLink>
      <div v-else class="document-editing" :aria-busy="loading">
        <p v-if="loading && editor" class="document-loading" role="status">
          正在打开文档…
        </p>
        <nav class="document-navigation" aria-label="文档导航">
          <RouterLink :to="`/projects/${projectId}/materials`" class="button"
            ><ArrowLeft :size="16" />研究材料</RouterLink
          >
          <AppSelect
            class="document-switch"
            :model-value="itemId"
            :options="materialOptions"
            :disabled="listLoading"
            aria-label="切换研究材料"
            @update:model-value="switchMaterial"
          />
          <button v-if="canCreate" :disabled="creating" @click="createDoc">
            <Plus :size="16" />新建文档
          </button>
        </nav>
        <p v-if="current?.archived_at" class="muted" role="status">
          材料已归档。<RouterLink :to="`/projects/${projectId}/materials?archived=1`">查看归档材料</RouterLink>
        </p>
        <div :inert="loading || current?.id !== itemId">
          <header class="document-header">
            <input
              ref="titleInput"
              v-model="title"
              class="document-title-input"
              aria-label="文档标题"
              placeholder="输入文档标题"
              maxlength="300"
              :title="canEdit ? '点击修改标题' : undefined"
              @input="markChanged"
              @keydown.enter="commitTitle"
              :readonly="!canEdit || restoring"
            /><span class="save-state" aria-live="polite">{{
              saving
                ? "保存中…"
                : saveConflict
                  ? "版本冲突"
                  : !canEdit
                    ? "只读"
                    : titleBlank
                      ? "标题不能为空"
                      : saveFailed
                        ? "自动保存已暂停"
                        : dirty
                          ? "有未保存修改"
                          : message || "已保存"
            }}</span
            ><button
              v-if="canEdit"
              class="primary"
              @click="save"
              title="保存（Ctrl / ⌘ S）"
              aria-keyshortcuts="Control+S Meta+S"
              :disabled="saving || restoring || !dirty || saveConflict || titleBlank"
            >
              <Save :size="16" />{{ saving ? "保存中…" : saveFailed ? "重试保存" : "保存" }}
            </button>
            <button type="button" :disabled="loading || restoring" @click="restoreError = ''; historyOpen = true">
              <History :size="16" />历史
            </button>
            <DocumentTransfer v-if="current && editor" :project-id="projectId" :document-id="current.id"
              :title="title" :content="draftContent" :editable="canEdit" @imported="importedDocument" />
            <button type="button" :disabled="loading || restoring" :aria-expanded="commentsOpen" @click="openComments">
              <MessageSquare :size="16" />评论
            </button>
          </header>
          <p v-if="commentNotice" class="draft-warning" role="status">{{ commentNotice }}</p>
          <p v-if="draftError" class="draft-warning" role="alert">{{ draftError }}</p>
          <div v-if="recoveryDrafts.length" class="draft-recovery" aria-label="本地草稿">
            <div v-for="draft in recoveryDrafts" :key="draft.sessionId" class="draft-row">
              <span>{{ draft.title.trim() || current?.title || '未命名' }} · v{{ draft.baseVersion }} · {{ new Date(draft.updatedAt).toLocaleString() }}</span>
              <button v-if="canEdit" :disabled="saving || restoring || creating" @click="recoverDraft(draft)">恢复草稿</button>
              <button v-if="canCreate" :disabled="saving || restoring || creating" @click="saveConflictCopy(draft)">另存副本</button>
              <button :disabled="saving || restoring || creating" @click="discardDraft(draft)">删除草稿</button>
            </div>
          </div>
          <div v-if="saveConflict || savedCopyId" class="conflict-recovery">
            <button
              class="primary"
              type="button"
              :disabled="creating || saving"
              @click="saveConflictCopy()"
            >
              {{ creating ? "正在保存副本…" : "另存为副本" }}
            </button>
            <button
              type="button"
              :disabled="creating || saving"
              @click="reloadConflict"
            >
              重新载入
            </button>
            <RouterLink
              v-if="savedCopyId"
              :to="materialPath(projectId, savedCopyId, 'doc')"
              >查看已保存副本</RouterLink
            >
            <p v-if="message" role="status">{{ message }}</p>
          </div>
          <DocumentTools v-if="editor" ref="documentTools" :editor="editor" :editable="canEdit && !restoring" :has-citations="Boolean(documentCitations(draftContent).length)"
            @insert-result="openPicker('result')" @insert-reference="openPicker('reference')" @insert-bibliography="insertBibliography" @upload-image="uploadInput?.click()" />
          <input ref="uploadInput" type="file" accept="image/png,image/jpeg" class="visually-hidden" aria-label="上传文档图片" @change="upload" />
          <EditorPopover
            :open="Boolean(activePicker)"
            :anchor="insertionAnchor"
            :title="activePicker === 'result' ? '插入实验结果' : '插入文献来源'"
            @close="activePicker = undefined"
            @restore-focus="restoreEditorFocus"
          >
            <ReferencePicker
              v-if="activePicker === 'reference'"
              :project-id="projectId"
              @insert="insertReference"
            />
            <ResultPicker
              v-if="activePicker === 'result'"
              :project-id="projectId"
              @insert="insertResult"
            />
          </EditorPopover>
          <div class="document-paper">
            <PageLoading
              v-if="loading && !editor"
              label="正在打开文档…"
            /><EditorContent v-else :editor="editor" />
          </div>
        </div>
      </div>
    </div>
    <MaterialComments v-if="current && current.id === itemId" :key="current.id" ref="commentsPanel" :open="commentsOpen" @open-request="commentsOpen = true"
      :document-id="current.id" :version="current.version" kind="doc" :readonly="!canEdit" :selection="commentSelection"
      @close="commentsOpen = false" @clear-selection="commentSelection = undefined" @navigate-anchor="navigateComment" />
    <HistoryPanel v-if="current && current.id === itemId" v-model:open="historyOpen"
      :document-id="current.id" :current-version="current.version" :can-edit="canEdit"
      :busy="saving || restoring" :restore-error="restoreError" @restore="restoreVersion" />
  </section>
</template>

<style scoped>
.documents-workspace {
  display: block;
  min-width: 0;
  background: #fff;
}
.documents-workspace.with-comments { display: flex; flex-direction: row; align-items: flex-start; }
.documents-workspace :deep(.material-comments:not(.comments-drawer)) { position: sticky; top: 0; flex: 0 0 340px; height: calc(100dvh - var(--workspace-header-height, 52px)); }
.document-main {
  flex: 1; min-width: 0;
  padding: 0;
}
.document-editing {
  position: relative;
  min-height: calc(100dvh - var(--workspace-header-height, 52px));
}
.document-loading {
  position: absolute;
  top: 90px;
  right: var(--page-padding-x);
  z-index: 3;
  margin: 0;
  padding: 6px 10px;
  background: #fff;
  color: var(--muted);
  font-size: 13px;
}
.document-navigation {
  display: flex;
  align-items: center;
  gap: var(--control-gap);
  padding: var(--space-3) var(--page-padding-x);
  border-bottom: 1px solid var(--border);
}
.document-navigation :deep(.document-switch) {
  max-width: 320px;
  flex: 1;
  min-width: 0;
}
.document-navigation > button:last-child {
  margin-left: auto;
}
.document-header {
  padding: var(--page-padding-y) var(--page-padding-x) var(--space-4);
  margin: 0;
}
.document-title-input {
  font-size: 24px;
}
.draft-warning, .draft-recovery {
  margin: 0 var(--page-padding-x) var(--space-4);
}
.draft-warning { color: var(--danger); }
.draft-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--control-gap);
  padding: var(--space-2) 0;
}
.draft-row > span { flex: 1 1 220px; font-size: 13px; }
.conflict-recovery {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--control-gap);
  padding: 0 var(--page-padding-x) var(--space-4);
}
.conflict-recovery p {
  flex-basis: 100%;
  margin: 0;
  color: var(--muted);
  font-size: 13px;
}
.save-state {
  color: var(--muted);
  font-size: 12px;
}
.editor-toolbar {
  position: sticky;
  top: var(--workspace-sticky-offset, 0px);
  z-index: 2;
  padding: var(--space-2) var(--page-padding-x);
  border-width: 1px 0;
  border-radius: 0;
}
.editor-toolbar button,
.toolbar-upload {
  min-height: 34px;
}
.toolbar-upload:has(input:focus-visible) {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.document-paper {
  border: 0;
  border-radius: 0;
  padding: var(--section-gap) var(--page-padding-x);
}
.document-paper :deep(.tiptap) {
  min-height: calc(100dvh - 340px);
  font-size: 16px;
  line-height: 1.9;
}
.document-paper :deep(.tiptap a) {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.document-main > .error,
.document-main > .muted {
  margin: var(--space-4) var(--page-padding-x);
}
@media (max-width: 700px) {
  .document-navigation {
    gap: 8px;
    flex-wrap: wrap;
  }
  .document-navigation :deep(.document-switch) {
    order: 3;
    flex-basis: 100%;
    max-width: none;
  }
  .document-header {
    flex-wrap: wrap;
    gap: var(--control-gap);
  }
  .document-title-input {
    flex-basis: 100%;
    font-size: 21px;
  }
}
</style>
