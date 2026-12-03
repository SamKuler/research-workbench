<script setup lang="ts">
import { computed, ref } from "vue";
import {
  ListboxRoot,
  ListboxFilter,
  ListboxContent,
  ListboxItem,
} from "reka-ui";
import { Search } from "lucide-vue-next";
export interface InsertionItem {
  id: string;
  title: string;
  description: string;
}
const props = defineProps<{
  items: InsertionItem[];
  label: string;
  loading: boolean;
  error: string;
  busy?: boolean;
}>();
const emit = defineEmits<{ select: [id: string]; retry: [] }>();
const query = ref("");
const filtered = computed(() =>
  props.items.filter((item) =>
    `${item.title} ${item.description}`
      .toLocaleLowerCase()
      .includes(query.value.trim().toLocaleLowerCase()),
  ),
);
</script>
<template>
  <ListboxRoot :disabled="busy" :model-value="null">
    <div class="insertion-search">
      <Search :size="16" /><ListboxFilter
        v-model="query"
        data-picker-search
        :aria-label="label"
        :placeholder="label"
        :auto-focus="true"
      />
    </div>
    <slot />
    <p v-if="loading" class="picker-status" role="status">正在读取…</p>
    <div v-else-if="error" class="picker-status" role="alert">
      <p>{{ error }}</p>
      <button type="button" @click="emit('retry')">重新读取</button>
    </div>
    <ListboxContent v-else class="insertion-items" aria-label="匹配条目">
      <ListboxItem
        v-for="item in filtered"
        :key="item.id"
        :value="item.id"
        class="insertion-item"
        @select="emit('select', item.id)"
        ><strong>{{ item.title }}</strong
        ><small>{{ item.description }}</small></ListboxItem
      >
      <p v-if="!filtered.length" class="picker-status">
        {{ items.length ? "没有匹配的条目" : "项目暂无可插入的条目" }}
      </p>
    </ListboxContent>
    <p v-if="busy" class="picker-status" role="status">正在插入…</p>
  </ListboxRoot>
</template>
<style scoped>
.insertion-search {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 0 9px;
}
.insertion-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  padding: 9px 0;
  background: transparent;
}
.insertion-search:focus-within {
  border-color: var(--accent);
}
.insertion-items {
  max-height: 260px;
  overflow: auto;
  margin-top: 8px;
}
.insertion-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px;
  border-radius: 3px;
  cursor: pointer;
  overflow-wrap: anywhere;
  font-size: 13px;
}
.insertion-item strong {
  font-weight: 500;
}
.insertion-item small {
  color: var(--muted);
  line-height: 1.5;
}
.insertion-item[data-highlighted] {
  background: #eef2f5;
  outline: none;
}
.insertion-item[data-disabled] {
  opacity: 0.5;
  pointer-events: none;
}
.picker-status {
  font-size: 13px;
  padding: 12px 6px;
  color: var(--muted);
}
</style>
