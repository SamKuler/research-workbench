<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import type { Editor } from '@tiptap/vue-3';
import type { Transaction } from '@tiptap/pm/state';
import { Bold, Italic, Underline, Strikethrough, Code, List, ListOrdered, Quote, Undo2, Redo2, AlignLeft, AlignCenter, AlignRight, AlignJustify, X } from 'lucide-vue-next';
import katex from 'katex';
import AppSelect from './ui/AppSelect.vue';
import type { MathKind } from '../extensions/documentExtensions';
import { findDocumentText, replaceDocumentMatches } from '../lib/documentSearch';

const props = defineProps<{ editor: Editor; editable: boolean; hasCitations?: boolean }>();
const emit = defineEmits<{ 'insert-result': []; 'insert-reference': []; 'insert-bibliography': []; 'upload-image': [] }>();
type Panel = 'table' | 'image' | 'outline' | 'search' | 'link' | 'math';
const panel = ref<Panel>();
const expanded = ref(false);
const revision = ref(0);
const query = ref(''), replacement = ref(''), caseSensitive = ref(false);
const link = ref(''), error = ref('');
const imageWidth = ref(''), imageHeight = ref(''), imageAlt = ref(''), imageAlignment = ref('left');
const latex = ref(''), mathKind = ref<MathKind>('inlineMath'), mathPosition = ref<number>();
const mathInput = ref<HTMLTextAreaElement>();
const headingOptions = [{ value: 'paragraph', label: '正文' }, ...[1, 2, 3, 4, 5, 6].map(level => ({ value: String(level), label: `标题 ${level}` }))];
const alignmentOptions = [{ value: 'left', label: '左对齐' }, { value: 'center', label: '居中' }, { value: 'right', label: '右对齐' }];
const mathOptions = [{ value: 'inlineMath', label: '行内公式' }, { value: 'blockMath', label: '独立公式' }];
const textFormats = [
  { name: 'italic', label: '斜体', icon: Italic, run: () => props.editor.chain().focus().toggleItalic().run() },
  { name: 'underline', label: '下划线', icon: Underline, run: () => props.editor.chain().focus().toggleUnderline().run() },
  { name: 'strike', label: '删除线', icon: Strikethrough, run: () => props.editor.chain().focus().toggleStrike().run() },
  { name: 'code', label: '行内代码', icon: Code, run: () => props.editor.chain().focus().toggleCode().run() },
];
const blockFormats = [
  { name: 'bulletList', label: '无序列表', icon: List, run: () => props.editor.chain().focus().toggleBulletList().run() },
  { name: 'orderedList', label: '有序列表', icon: ListOrdered, run: () => props.editor.chain().focus().toggleOrderedList().run() },
  { name: 'blockquote', label: '引用', icon: Quote, run: () => props.editor.chain().focus().toggleBlockquote().run() },
];
const alignments = [
  { value: 'left', label: '左对齐', icon: AlignLeft }, { value: 'center', label: '居中', icon: AlignCenter },
  { value: 'right', label: '右对齐', icon: AlignRight }, { value: 'justify', label: '两端对齐', icon: AlignJustify },
];
const tableActions = [
  { label: '上方插行', command: 'addRowBefore' }, { label: '下方插行', command: 'addRowAfter' },
  { label: '左侧插列', command: 'addColumnBefore' }, { label: '右侧插列', command: 'addColumnAfter' },
  { label: '删除行', command: 'deleteRow' }, { label: '删除列', command: 'deleteColumn' },
  { label: '合并单元格', command: 'mergeCells' }, { label: '拆分单元格', command: 'splitCell' },
  { label: '切换表头行', command: 'toggleHeaderRow' }, { label: '切换表头列', command: 'toggleHeaderColumn' },
  { label: '切换表头单元格', command: 'toggleHeaderCell' }, { label: '删除表格', command: 'deleteTable' },
] as const;
type TableCommand = typeof tableActions[number]['command'];
const heading = computed(() => { revision.value; return props.editor.isActive('heading') ? String(props.editor.getAttributes('heading').level) : 'paragraph'; });
const matches = computed(() => { revision.value; return findDocumentText(props.editor.state.doc, query.value, caseSensitive.value); });
const currentMatch = computed(() => { revision.value; return matches.value.findIndex(match => match.from === props.editor.state.selection.from && match.to === props.editor.state.selection.to); });
const outline = computed(() => {
  revision.value;
  const entries: { pos: number; level: number; text: string }[] = [];
  props.editor.state.doc.descendants((node, pos) => {
    if (node.type.name === 'heading') entries.push({ pos, level: node.attrs.level, text: node.textContent || '空标题' });
  });
  return entries;
});
const mathPreview = computed(() => {
  try { return { html: katex.renderToString(latex.value, { displayMode: mathKind.value === 'blockMath', throwOnError: true, trust: false }), error: '' }; }
  catch (reason) { return { html: '', error: reason instanceof Error ? reason.message : '公式格式有误' }; }
});
function transaction({ transaction }: { transaction: Transaction }) {
  revision.value++;
  if (transaction.docChanged && mathPosition.value !== undefined) {
    const mapped = transaction.mapping.mapResult(mathPosition.value);
    if (mapped.deleted) { panel.value = undefined; mathPosition.value = undefined; }
    else mathPosition.value = mapped.pos;
  }
}
function syncImage() {
  if (!props.editor.isActive('image')) return;
  const attrs = props.editor.getAttributes('image');
  imageWidth.value = attrs.width == null ? '' : String(attrs.width);
  imageHeight.value = attrs.height == null ? '' : String(attrs.height);
  imageAlt.value = attrs.alt || '';
  imageAlignment.value = attrs.alignment || 'left';
}
function selectionChanged() { if (panel.value === 'image') syncImage(); }
watch(() => props.editor, (editor, previous) => {
  previous?.off('transaction', transaction); previous?.off('selectionUpdate', selectionChanged);
  editor.on('transaction', transaction); editor.on('selectionUpdate', selectionChanged);
  panel.value = undefined; mathPosition.value = undefined; revision.value++;
}, { immediate: true });
watch(() => props.editable, editable => { if (!editable && panel.value !== 'search' && panel.value !== 'outline') panel.value = undefined; });
onBeforeUnmount(() => { props.editor.off('transaction', transaction); props.editor.off('selectionUpdate', selectionChanged); });
function togglePanel(next: Panel) {
  error.value = '';
  panel.value = panel.value === next ? undefined : next;
  if (next === 'image') syncImage();
  if (next === 'link') link.value = props.editor.getAttributes('link').href || '';
}
function setHeading(value: string) {
  if (value === 'paragraph') props.editor.chain().focus().setParagraph().run();
  else props.editor.chain().focus().setHeading({ level: Number(value) as 1 | 2 | 3 | 4 | 5 | 6 }).run();
}
function tableCommand(command: TableCommand) { props.editor.chain().focus()[command]().run(); }
function saveLink() {
  if (!props.editable) return;
  const href = link.value.trim();
  if (!href) { props.editor.chain().focus().extendMarkRange('link').unsetLink().run(); panel.value = undefined; return; }
  let valid = false;
  try { valid = ['http:', 'https:', 'mailto:', 'tel:'].includes(new URL(href).protocol); } catch { /* Require an explicit supported URL scheme. */ }
  if (!valid) { error.value = '请输入完整的 https://、http://、mailto: 或 tel: 地址。'; return; }
  const chain = props.editor.chain().focus().extendMarkRange('link');
  if (props.editor.state.selection.empty && !props.editor.isActive('link')) chain.insertContent({ type: 'text', text: href, marks: [{ type: 'link', attrs: { href } }] }).run();
  else chain.setLink({ href }).run();
  panel.value = undefined;
}
function saveImage() {
  if (!props.editable || !props.editor.isActive('image')) return;
  const width = String(imageWidth.value).trim() ? Number(imageWidth.value) : null;
  const height = String(imageHeight.value).trim() ? Number(imageHeight.value) : null;
  if ([width, height].some(value => value !== null && (!Number.isFinite(value) || value <= 0))) { error.value = '图片尺寸需要大于 0；留空使用原始尺寸。'; return; }
  props.editor.chain().focus().updateAttributes('image', { width, height, alt: imageAlt.value, alignment: imageAlignment.value }).run();
  error.value = '';
}
function navigateMatch(direction: number) {
  if (!matches.value.length) return;
  let index = currentMatch.value;
  if (index >= 0) index = (index + direction + matches.value.length) % matches.value.length;
  else if (direction > 0) { index = matches.value.findIndex(match => match.from >= props.editor.state.selection.to); if (index < 0) index = 0; }
  else { index = matches.value.length - 1; while (index >= 0 && matches.value[index]!.to > props.editor.state.selection.from) index--; if (index < 0) index = matches.value.length - 1; }
  props.editor.chain().focus().setTextSelection(matches.value[index]!).scrollIntoView().run();
}
function replace(all: boolean) {
  if (!props.editable || !query.value) return;
  const selected = all ? matches.value : currentMatch.value < 0 ? [] : [matches.value[currentMatch.value]!];
  if (!selected.length) { navigateMatch(1); return; }
  props.editor.view.dispatch(replaceDocumentMatches(props.editor.state.tr, selected, replacement.value));
  if (!all) navigateMatch(1);
}
function goToHeading(pos: number) { props.editor.chain().focus().setTextSelection(pos + 1).scrollIntoView().run(); }
async function openMath(kind: MathKind = 'inlineMath', pos?: number) {
  if (!props.editable) return;
  mathKind.value = kind; mathPosition.value = pos;
  latex.value = pos === undefined ? '' : props.editor.state.doc.nodeAt(pos)?.attrs.latex || '';
  if (pos !== undefined) props.editor.commands.setNodeSelection(pos);
  panel.value = 'math'; error.value = '';
  await nextTick(); mathInput.value?.focus();
}
function saveMath() {
  if (!props.editable || !latex.value.trim() || mathPreview.value.error) return;
  const attrs = { latex: latex.value.trim() };
  const chain = props.editor.chain().focus();
  if (mathPosition.value === undefined) {
    if (mathKind.value === 'inlineMath') chain.insertInlineMath(attrs).run();
    else chain.insertBlockMath(attrs).run();
  } else {
    if (mathKind.value === 'inlineMath') chain.updateInlineMath({ ...attrs, pos: mathPosition.value }).run();
    else chain.updateBlockMath({ ...attrs, pos: mathPosition.value }).run();
  }
  panel.value = undefined; mathPosition.value = undefined;
}
defineExpose({ openMath });
</script>

<template>
  <div class="document-tools" :class="{ expanded }" :data-revision="revision">
    <div class="tool-row" role="group" aria-label="文档工具">
      <template v-if="editable">
        <button type="button" aria-label="撤销" title="撤销" :disabled="!editor.can().undo()" @mousedown.prevent @click="editor.chain().focus().undo().run()"><Undo2 :size="16" /></button>
        <button type="button" aria-label="重做" title="重做" :disabled="!editor.can().redo()" @mousedown.prevent @click="editor.chain().focus().redo().run()"><Redo2 :size="16" /></button>
        <span class="tool-divider" aria-hidden="true" />
        <div class="heading-select"><AppSelect aria-label="段落样式" :model-value="heading" :options="headingOptions" @update:model-value="setHeading" /></div>
        <span class="tool-divider" aria-hidden="true" />
        <button type="button" aria-label="粗体" title="粗体" :aria-pressed="editor.isActive('bold')" @mousedown.prevent @click="editor.chain().focus().toggleBold().run()"><Bold :size="16" /></button>
        <button type="button" class="more-tools" :aria-label="expanded ? '收起更多工具' : '更多工具'" :aria-expanded="expanded" @mousedown.prevent @click="expanded = !expanded">{{ expanded ? '收起' : '更多' }}</button>
        <div class="extra-tool">
          <button v-for="format in textFormats" :key="format.name" type="button" :aria-label="format.label" :title="format.label" :aria-pressed="editor.isActive(format.name)" @mousedown.prevent @click="format.run"><component :is="format.icon" :size="16" /></button>
          <span class="tool-divider" aria-hidden="true" />
          <button v-for="format in blockFormats" :key="format.name" type="button" :aria-label="format.label" :title="format.label" :aria-pressed="editor.isActive(format.name)" @mousedown.prevent @click="format.run"><component :is="format.icon" :size="16" /></button>
          <button type="button" :aria-pressed="editor.isActive('codeBlock')" @mousedown.prevent @click="editor.chain().focus().toggleCodeBlock().run()">代码块</button>
          <span class="tool-divider" aria-hidden="true" />
          <button v-for="alignment in alignments" :key="alignment.value" type="button" :aria-label="alignment.label" :title="alignment.label" :aria-pressed="editor.isActive({ textAlign: alignment.value })" @mousedown.prevent @click="editor.chain().focus().setTextAlign(alignment.value).run()"><component :is="alignment.icon" :size="16" /></button>
          <span class="tool-divider" aria-hidden="true" />
          <button type="button" @mousedown.prevent @click="editor.chain().focus().unsetAllMarks().clearNodes().run()">清除格式</button>
        </div>
      </template>
    </div>
    <div class="tool-row secondary-tools" role="group" aria-label="插入与导航">
      <template v-if="editable">
        <button type="button" class="extra-tool" :aria-expanded="panel === 'link'" @click="togglePanel('link')">链接</button>
        <button type="button" class="extra-tool" :aria-expanded="panel === 'table'" @click="togglePanel('table')">表格</button>
        <button type="button" class="extra-tool" :aria-expanded="panel === 'image'" @click="togglePanel('image')">图片</button>
        <button type="button" class="extra-tool" :aria-expanded="panel === 'math'" @click="openMath()">公式</button>
        <span class="tool-divider" aria-hidden="true" />
        <button type="button" class="tool-accent" @mousedown.prevent @click="emit('insert-result')">实验结果</button>
        <button type="button" class="tool-accent" @mousedown.prevent @click="emit('insert-reference')">文献引用</button>
        <button type="button" class="extra-tool" :disabled="!hasCitations" @mousedown.prevent @click="emit('insert-bibliography')">生成参考文献</button>
      </template>
      <span v-if="editable" class="tool-spacer" aria-hidden="true" />
      <button type="button" :aria-expanded="panel === 'outline'" @click="togglePanel('outline')">目录</button>
      <button type="button" :aria-expanded="panel === 'search'" @click="togglePanel('search')">{{ editable ? '查找与替换' : '查找' }}</button>
    </div>
    <section v-if="panel" class="tool-panel" :aria-label="({ table: '表格工具', image: '图片工具', outline: '文档目录', search: '查找与替换', link: '链接', math: '公式' })[panel]">
      <button type="button" class="close-panel" aria-label="关闭工具面板" @click="panel = undefined"><X :size="16" /></button>
      <div v-if="panel === 'table'" class="tool-row table-tools">
        <button type="button" :disabled="editor.isActive('table')" @mousedown.prevent @click="editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()">插入 3 × 3 表格</button>
        <button v-for="action in tableActions" :key="action.command" type="button" :disabled="!editor.can()[action.command]()" @mousedown.prevent @click="tableCommand(action.command)">{{ action.label }}</button>
      </div>
      <form v-else-if="panel === 'link'" class="tool-form" @submit.prevent="saveLink">
        <label class="grow">链接地址<input v-model="link" type="text" inputmode="url" placeholder="https://example.org" /></label>
        <button type="submit">应用</button>
        <button type="button" :disabled="!editor.isActive('link')" @click="link = ''; saveLink()">移除链接</button>
      </form>
      <div v-else-if="panel === 'image'">
        <button type="button" @click="emit('upload-image')">上传图片</button>
        <form v-if="editor.isActive('image')" class="tool-form image-form" @submit.prevent="saveImage">
          <label>宽度（px）<input v-model="imageWidth" type="number" min="1" placeholder="自动" /></label>
          <label>高度（px）<input v-model="imageHeight" type="number" min="1" placeholder="自动" /></label>
          <label>对齐<AppSelect v-model="imageAlignment" :options="alignmentOptions" aria-label="图片对齐" /></label>
          <label class="grow">替代文本<input v-model="imageAlt" type="text" /></label>
          <button type="submit">应用</button>
        </form>
        <p v-else class="tool-hint">选中图片后可调整尺寸、对齐和替代文本。</p>
      </div>
      <nav v-else-if="panel === 'outline'" class="document-outline" aria-label="文档标题">
        <button v-for="entry in outline" :key="entry.pos" type="button" :style="{ paddingInlineStart: `${(entry.level - 1) * 14 + 8}px` }" @click="goToHeading(entry.pos)">{{ entry.text }}</button>
        <p v-if="!outline.length" class="tool-hint">暂无标题。</p>
      </nav>
      <div v-else-if="panel === 'search'">
        <form class="tool-form" @submit.prevent="navigateMatch(1)">
          <label class="grow">查找<input v-model="query" type="search" /></label>
          <label class="checkbox-label"><input v-model="caseSensitive" type="checkbox" />区分大小写</label>
          <span class="match-count" role="status">{{ currentMatch + 1 }} / {{ matches.length }}</span>
          <button type="button" :disabled="!matches.length" @click="navigateMatch(-1)">上一处</button>
          <button type="submit" :disabled="!matches.length">下一处</button>
        </form>
        <form v-if="editable" class="tool-form" @submit.prevent="replace(false)">
          <label class="grow">替换为<input v-model="replacement" type="text" /></label>
          <button type="submit" :disabled="!matches.length">替换</button>
          <button type="button" :disabled="!matches.length" @click="replace(true)">全部替换</button>
        </form>
      </div>
      <form v-else-if="panel === 'math'" class="math-form" @submit.prevent="saveMath">
        <label>公式类型<AppSelect v-model="mathKind" :options="mathOptions" :disabled="mathPosition !== undefined" aria-label="公式类型" /></label>
        <label>LaTeX<textarea ref="mathInput" v-model="latex" rows="3" placeholder="E = mc^2" @keydown.ctrl.enter.prevent="saveMath" @keydown.meta.enter.prevent="saveMath" /></label>
        <p v-if="mathPreview.error" class="error" role="alert">{{ mathPreview.error }}</p>
        <div v-else class="math-preview" aria-label="公式预览" v-html="mathPreview.html" />
        <button type="submit" :disabled="!latex.trim() || Boolean(mathPreview.error)">{{ mathPosition === undefined ? '插入公式' : '更新公式' }}</button>
      </form>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </section>
  </div>
</template>

<style scoped>
.document-tools { border-bottom: 1px solid var(--border); background: var(--surface); padding: 8px var(--page-padding-x, 16px); }
.tool-row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1); }
.more-tools { display: none; }
.tool-row > div.extra-tool { display: contents; }
.tool-row:empty { display: none; }
.tool-row button { min-width: 32px; min-height: 32px; padding: 5px 8px; border: 1px solid transparent; border-radius: 5px; background: transparent; font-size: 13px; font-weight: 400; color: #39424d; }
.tool-row button:hover:not(:disabled), .tool-row button[aria-pressed='true'], .tool-row button[aria-expanded='true'] { color: var(--accent); background: #eaf2f5; border-color: transparent; }
.tool-row button.tool-accent { color: var(--accent); font-weight: 500; }
.tool-divider { width: 1px; height: 18px; background: var(--border); margin: 0 5px; flex-shrink: 0; }
.tool-spacer { flex: 1 1 8px; }
.heading-select { flex: 0 0 108px; min-width: 0; }
.heading-select :deep(.app-select-trigger) { min-height: 32px; padding: 4px 8px; }
.secondary-tools { margin-top: 6px; padding-top: 6px; border-top: 1px solid #eef0f3; }
.tool-panel { position: relative; padding: 12px 38px 4px 4px; border-top: 1px solid var(--border); margin-top: 8px; }
.close-panel { position: absolute; right: 0; top: 7px; width: 32px; height: 32px; padding: 5px; border-color: transparent; background: transparent; }
.close-panel:hover { background: var(--control-hover); border-color: transparent; }
.tool-form { display: flex; flex-wrap: wrap; align-items: end; gap: 10px; margin-bottom: 10px; }
.tool-form label, .math-form label { display: grid; gap: 5px; font-size: 12px; color: var(--muted); }
.tool-form input, .math-form textarea { width: 100%; min-width: 0; }
.tool-form .grow { flex: 1 1 220px; }
.image-form { margin-top: 12px; }
.image-form label:not(.grow) { width: 120px; }
.tool-form .checkbox-label { display: flex; align-items: center; min-height: 38px; white-space: nowrap; }
.checkbox-label input { width: auto; }
.tool-hint { margin: 10px 0; color: var(--muted); font-size: 13px; }
.match-count { min-width: 45px; align-self: center; font-size: 12px; font-variant-numeric: tabular-nums; }
.document-outline { max-height: 240px; overflow-y: auto; display: grid; }
.document-outline button { border: 0; background: transparent; text-align: left; justify-content: flex-start; overflow-wrap: anywhere; font-weight: 400; }
.math-form { display: grid; gap: 10px; }
.math-form > label:first-child { max-width: 160px; }
.math-form textarea { font-family: ui-monospace, monospace; resize: vertical; }
.math-form > button { justify-self: start; }
.math-preview { overflow: auto; padding: 8px; min-height: 40px; }
@container material (max-width: 900px) {
  .document-tools { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1); }
  .tool-row button { min-height: var(--control-height); min-width: var(--control-height); }
  .heading-select { flex-basis: 96px; }
  .heading-select :deep(.app-select-trigger) { min-height: var(--control-height); }
  .more-tools { display: inline-flex; }
  .tool-spacer, .tool-divider, .document-tools:not(.expanded) .extra-tool { display: none; }
  .secondary-tools { margin-top: 0; padding-top: 0; border: 0; }
  .tool-panel { flex: 1 0 100%; min-width: 0; }
}
@container material (max-width: 600px) {
  .tool-form .grow { flex-basis: 100%; }
  .image-form label:not(.grow) { flex: 1 1 100px; }
}
</style>
