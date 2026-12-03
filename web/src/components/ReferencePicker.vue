<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api } from "../lib/api";
import { referenceSource, type Reference } from "../lib/references";
import InsertionSearch from "./InsertionSearch.vue";
export interface CitationSnapshot {
  title: string;
  metadata: string;
  url: string;
}
const props = defineProps<{ projectId: string }>();
const emit = defineEmits<{ insert: [citation: CitationSnapshot] }>();
const references = ref<Reference[]>([]),
  loading = ref(true),
  error = ref("");
let request = 0;
const items = computed(() =>
  references.value.map((item) => ({
    id: item.id,
    title: item.title,
    description: [item.authors, item.year, item.venue]
      .filter((value) => value !== null && value !== "")
      .join("，"),
  })),
);
async function load() {
  const session = ++request;
  loading.value = true;
  error.value = "";
  try {
    const data = await api<Reference[]>(
      `/references?project_id=${props.projectId}`,
    );
    if (session === request) references.value = data;
  } catch (reason) {
    if (session === request)
      error.value = reason instanceof Error ? reason.message : "文献读取失败";
  } finally {
    if (session === request) loading.value = false;
  }
}
function insert(id: string) {
  const item = references.value.find((item) => item.id === id);
  if (item)
    emit("insert", {
      title: item.title,
      metadata: items.value.find((item) => item.id === id)!.description,
      url: referenceSource(item),
    });
}
watch(() => props.projectId, load, { immediate: true });
onBeforeUnmount(() => request++);
</script>
<template>
  <InsertionSearch
    :items="items"
    label="搜索文献标题、作者或年份"
    :loading="loading"
    :error="error"
    @select="insert"
    @retry="load"
  />
</template>
