<template>
  <div v-if="initializationError" class="initialization-error" role="alert">{{ initializationError }}</div>
  <template v-else-if="initialized && slidesStore.slides.length">
    <div v-if="readonly" class="readonly-deck" ref="preview">
      <ThumbnailSlide
        :slide="slidesStore.currentSlide"
        :size="Math.min(previewWidth - 24, Math.max(100, (previewHeight - 76) / slidesStore.viewportRatio))"
      />
      <nav aria-label="幻灯片翻页">
        <button type="button" :disabled="slidesStore.slideIndex === 0"
          @click="slidesStore.updateSlideIndex(slidesStore.slideIndex - 1)">上一页</button>
        <span>{{ slidesStore.slideIndex + 1 }} / {{ slidesStore.slides.length }}</span>
        <button type="button" :disabled="slidesStore.slideIndex === slidesStore.slides.length - 1"
          @click="slidesStore.updateSlideIndex(slidesStore.slideIndex + 1)">下一页</button>
      </nav>
    </div>
    <Screen v-else-if="screening" />
    <Editor v-else-if="desktop" />
    <Mobile v-else />
    <p v-if="selectedSource && !screening" class="result-source" role="status">
      来源：{{ selectedSource.title }} · v{{ selectedSource.rendered_revision }} ·
      {{ selectedSource.detached ? '独立数据' : selectedSource.revision === null ? '随结果更新' : '固定版本' }}
    </p>
  </template>
  <FullscreenSpin v-else tip="正在载入演示稿…" loading :mask="false" />
</template>

<script lang="ts" setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { nanoid } from 'nanoid'
import { useScreenStore, useMainStore, useSnapshotStore, useSlidesStore } from '@/store'
import { LOCALSTORAGE_KEY_DISCARDED_DB } from '@/configs/storage'
import { deleteDiscardedDB } from '@/utils/database'
import { isPC } from '@/utils/common'
import type { PPTChartElement, PPTImageElement, ReferenceCitation, ResultReference, Slide, SlideTheme } from '@/types/slides'
import useExport from '@/hooks/useExport'
import api from '@/services'

import Editor from './views/Editor/index.vue'
import Screen from './views/Screen/index.vue'
import Mobile from './views/Mobile/index.vue'
import ThumbnailSlide from './views/components/ThumbnailSlide/index.vue'
import FullscreenSpin from '@/components/FullscreenSpin.vue'

interface DeckContent {
  source_document?: { id: string; version: number; title: string }
  slides?: Slide[]
  theme?: SlideTheme
  viewportSize?: number
  viewportRatio?: number
}

interface ResultImage {
  reference: ResultReference
  src: string
  width: number
  height: number
}

const wideViewport = window.matchMedia('(min-width: 720px)')
const desktop = ref(isPC() && wideViewport.matches)
function updateLayout() {
  desktop.value = isPC() && wideViewport.matches
}
const mainStore = useMainStore()
const slidesStore = useSlidesStore()
const snapshotStore = useSnapshotStore()
const screenStore = useScreenStore()
const { screening } = storeToRefs(screenStore)
const { exportPPTX } = useExport()
type ResultChart = Pick<PPTChartElement, 'chartType' | 'data' | 'result_reference'>
const selectedSource = computed(() => {
  const element = mainStore.handleElement
  if (!element || (element.type !== 'chart' && element.type !== 'image')) return undefined
  const source = element.result_reference || (element.type === 'chart' ? element.result_source : undefined)
  return source ? { ...source, detached: !element.result_reference } : undefined
})
watch(() => slidesStore.currentSlide?.id, slideId => {
  if (embedded && initialized.value) send({ type: 'active-slide', slideId })
})
const params = new URLSearchParams(window.location.search)
const embedded = params.get('mode') === 'workbench' && window.parent !== window
const initialized = ref(false)
const initializationError = ref('')
const readonly = ref(false)
const preview = ref<HTMLElement>()
const previewWidth = ref(800)
const previewHeight = ref(500)
let loading = false
let hasSnapshotDatabase = false
let sourceDocument: DeckContent['source_document']
let externalTitleSync = false

const previewObserver = new ResizeObserver(entries => {
  const { width, height } = entries[0].contentRect
  previewWidth.value = Math.max(124, width)
  previewHeight.value = height
})
watch(preview, element => {
  previewObserver.disconnect()
  if (element) previewObserver.observe(element)
})

function send(message: object) {
  window.parent.postMessage({ channel: 'research-workbench/slides', ...message }, location.origin)
}

function content() {
  const { slides, theme, viewportSize, viewportRatio, title } = slidesStore
  return JSON.parse(JSON.stringify({ title, content: { slides, theme, viewportSize, viewportRatio, ...(sourceDocument ? { source_document: sourceDocument } : {}) } }))
}

async function load(title: string, deck: DeckContent, canEdit: boolean) {
  sourceDocument = deck.source_document ? { ...deck.source_document } : undefined
  readonly.value = !canEdit
  if (deck.viewportSize) slidesStore.setViewportSize(deck.viewportSize)
  if (deck.viewportRatio) slidesStore.setViewportRatio(deck.viewportRatio)
  slidesStore.setTitle(title)
  slidesStore.setSlides(deck.slides?.length ? deck.slides : [{ id: nanoid(10), elements: [] }], deck.theme)
  if (canEdit) {
    await deleteDiscardedDB(!embedded)
    await snapshotStore.initSnapshotDatabase()
    hasSnapshotDatabase = true
  }
  initialized.value = true
  if (embedded) {
    send({ type: 'loaded', slideId: slidesStore.currentSlide?.id, ...content() })
    if (canEdit) {
      watch(
        () => slidesStore.title,
        () => {
          if (externalTitleSync) {
            externalTitleSync = false
            return
          }
          send({ type: 'changed', titleChanged: true, ...content() })
        },
        { flush: 'sync' },
      )
      watch(
        () => [slidesStore.slides, slidesStore.theme, slidesStore.viewportSize, slidesStore.viewportRatio],
        () => send({ type: 'changed', titleChanged: false, ...content() }),
        { deep: true, flush: 'post' },
      )
    }
  }
}

function insert(image: ResultImage) {
  const { viewportSize, viewportRatio } = slidesStore
  const slideHeight = viewportSize * viewportRatio
  const scale = Math.min(viewportSize * 0.75 / image.width, slideHeight * 0.75 / image.height)
  const width = image.width * scale
  const height = image.height * scale
  const id = nanoid(10)
  slidesStore.addElement({
    id, type: 'image', src: image.src, fixedRatio: true, rotate: 0, width, height,
    left: (viewportSize - width) / 2,
    top: (slideHeight - height) / 2,
    result_reference: image.reference,
  })
  mainStore.setActiveElementIdList([id])
  void snapshotStore.addSnapshot()
}

function insertChart(chart: ResultChart) {
  const { viewportSize, viewportRatio, theme } = slidesStore
  const id = nanoid(10)
  slidesStore.addElement({
    ...chart, id, type: 'chart', rotate: 0,
    width: viewportSize * 0.8, height: viewportSize * viewportRatio * 0.8,
    left: viewportSize * 0.1, top: viewportSize * viewportRatio * 0.1,
    themeColors: [...theme.themeColors], textColor: theme.fontColor,
  })
  mainStore.setActiveElementIdList([id])
  void snapshotStore.addSnapshot()
}

function insertReference(citation: ReferenceCitation) {
  if (!citation || typeof citation.referenceId !== 'string' || !citation.snapshot ||
    !Number.isInteger(citation.snapshot.version) || citation.snapshot.version < 1) return
  const { snapshot } = citation
  const metadata = [snapshot.authors, snapshot.year, snapshot.venue].filter(value => value !== null && value !== '').join('，')
  const { viewportSize, viewportRatio, theme } = slidesStore
  const paragraph = document.createElement('p')
  paragraph.style.fontSize = '18px'
  const title = document.createElement('strong')
  title.textContent = snapshot.title
  paragraph.append(title)
  paragraph.append(document.createElement('br'), document.createTextNode(metadata))
  let source: URL | undefined
  try { source = new URL(snapshot.url || (snapshot.doi ? `https://doi.org/${encodeURI(snapshot.doi)}` : '')) } catch { /* Reference without a source URL. */ }
  if (source) {
    if (source.protocol === 'http:' || source.protocol === 'https:') {
      const link = document.createElement('a')
      link.href = source.href
      link.textContent = source.href
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      paragraph.append(document.createElement('br'), link)
    }
  }
  const id = nanoid(10)
  slidesStore.addElement({
    id, type: 'text', content: paragraph.outerHTML, rotate: 0,
    reference_citations: [JSON.parse(JSON.stringify(citation))],
    left: viewportSize * 0.06, top: viewportSize * viewportRatio * 0.7,
    width: viewportSize * 0.88, height: 110,
    defaultFontName: theme.fontName, defaultColor: theme.fontColor,
  })
  mainStore.setActiveElementIdList([id])
  void snapshotStore.addSnapshot()
}

function refresh(images: ResultImage[], charts: ResultChart[] = []) {
  const chartById = new Map(charts.map(chart => [chart.result_reference!.result_id, chart]))
  const byId = new Map(images.map(image => [image.reference.result_id, image]))
  let changed = false
  for (const slide of slidesStore.slides) {
    for (const element of slide.elements) {
      if ((element.type !== 'image' && element.type !== 'chart') || element.result_reference?.revision !== null) continue
      const chart = chartById.get(element.result_reference.result_id)
      if (element.type === 'chart' && chart && chart.result_reference!.rendered_revision > element.result_reference.rendered_revision) {
        slidesStore.updateElement({ id: element.id, slideId: slide.id, props: chart, source: 'result-refresh' })
        changed = true
        continue
      }
      const image = byId.get(element.result_reference.result_id)
      if (!image || image.reference.rendered_revision <= element.result_reference.rendered_revision) continue
      const props: Partial<PPTImageElement> = { type: 'image', fixedRatio: true, src: image.src, result_reference: image.reference }
      slidesStore.updateElement({ id: element.id, slideId: slide.id, props })
      changed = true
    }
  }
  if (!changed) return
  if (readonly.value) send({ type: 'preview-refreshed', ...content() })
  else void snapshotStore.addSnapshot()
}

function fail(error: unknown) {
  initializationError.value = error instanceof Error ? error.message : '演示稿加载失败'
  if (embedded) send({ type: 'error', message: initializationError.value })
}

function onMessage(event: MessageEvent) {
  if (event.source !== window.parent || event.origin !== location.origin) return
  const message = event.data
  if (message?.channel !== 'research-workbench/slides') return
  if (message.type === 'load' && !loading) {
    loading = true
    void load(message.title, message.content, message.canEdit === true).catch(fail)
  }
  if (!initialized.value) return
  if (message.type === 'export') exportPPTX(slidesStore.slides, false, true)
  if (message.type === 'refresh') refresh(message.images, message.charts)
  if (message.type === 'select-slide') {
    const index = slidesStore.slides.findIndex(slide => slide.id === message.slideId)
    if (index >= 0) slidesStore.updateSlideIndex(index)
    send({ type: 'slide-selection', slideId: message.slideId, found: index >= 0 })
  }
  if (message.type === 'set-title' && !readonly.value && typeof message.title === 'string') {
    const next = message.title.trim()
    if (next && slidesStore.title !== next) {
      externalTitleSync = true
      slidesStore.setTitle(next)
      externalTitleSync = false
    }
  }
  if (message.type === 'insert-chart' && !readonly.value) insertChart(message.chart)
  if (message.type === 'insert' && !readonly.value) insert(message.image)
  if (message.type === 'insert-reference' && !readonly.value) insertReference(message.citation)
}

function saveShortcut(event: KeyboardEvent) {
  if (!initialized.value || readonly.value || !(event.ctrlKey || event.metaKey) ||
      event.altKey || event.shiftKey || event.key.toLowerCase() !== 's') return
  event.preventDefault()
  if (!event.repeat) send({ type: 'save' })
}

function markDiscarded(event: PageTransitionEvent) {
  if (!hasSnapshotDatabase || event.persisted) return
  const raw = localStorage.getItem(LOCALSTORAGE_KEY_DISCARDED_DB)
  const previous: string[] = raw ? JSON.parse(raw) : []
  previous.push(mainStore.databaseId)
  localStorage.setItem(LOCALSTORAGE_KEY_DISCARDED_DB, JSON.stringify(previous))
}

onMounted(async () => {
  window.addEventListener('pagehide', markDiscarded)
  wideViewport.addEventListener('change', updateLayout)
  if (embedded) {
    window.addEventListener('message', onMessage)
    window.addEventListener('keydown', saveShortcut)
    send({ type: 'ready' })
    return
  }
  try {
    if (params.get('mode') === 'audience') {
      slidesStore.setSlides([{ id: nanoid(10), elements: [] }])
      screenStore.setScreening(true)
      initialized.value = true
    }
    else {
      await load('未命名演示文稿', { slides: await api.getMockData<Slide[]>('slides') }, true)
    }
  }
  catch (error) {
    fail(error)
  }
})

onUnmounted(() => {
  window.removeEventListener('message', onMessage)
  window.removeEventListener('keydown', saveShortcut)
  window.removeEventListener('pagehide', markDiscarded)
  wideViewport.removeEventListener('change', updateLayout)
  previewObserver.disconnect()
})
</script>

<style lang="scss">
#app {
  height: 100%;
}
.result-source {
  position: fixed; bottom: 28px; left: 50%; transform: translateX(-50%); z-index: 10;
  max-width: 75%; margin: 0; padding: 4px 8px; font-size: 12px; background: white; color: #555;
  pointer-events: none;
}
.initialization-error {
  padding: 1rem;
}
.readonly-deck {
  display: grid;
  place-content: center;
  gap: 16px;
  height: 100%;
  text-align: center;
  background: #f1f1f1;
}
.readonly-deck nav {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 12px;
}
.readonly-deck button {
  padding: 6px 12px;
}
</style>
