import { onBeforeUnmount, type Ref } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';

export function useResultDraft(saving: Ref<boolean>, changed: () => boolean) {
  function canDiscard() {
    return !saving.value && (!changed() || window.confirm('结果修改尚未保存，是否放弃？'));
  }
  onBeforeRouteLeave(canDiscard);
  onBeforeRouteUpdate((to, from) => {
    if (to.params.projectId !== from.params.projectId || to.params.itemId !== from.params.itemId ||
        to.query.experiment_id !== from.query.experiment_id) return canDiscard();
  });
  function beforeUnload(event: BeforeUnloadEvent) {
    if (saving.value || changed()) {
      event.preventDefault();
      event.returnValue = '';
    }
  }
  window.addEventListener('beforeunload', beforeUnload);
  onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload));
  return canDiscard;
}
