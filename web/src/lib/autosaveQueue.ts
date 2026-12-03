/** Serializes saves while keeping only the latest editor state. */
export function createAutosaveQueue(options: {
  save: () => Promise<boolean>;
  hasChanges: () => boolean;
  delay?: number;
}) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running: Promise<boolean> | undefined;
  let requested = false;
  let paused = false;
  let cancelled = false;

  function clearTimer() {
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
  }
  function flush(retry = false): Promise<boolean> {
    clearTimer();
    if (cancelled || (paused && !retry)) return Promise.resolve(false);
    if (retry) paused = false;
    requested = true;
    if (running) return running;
    running = (async () => {
      while (requested && !cancelled && !paused) {
        requested = false;
        if (options.hasChanges() && !await options.save()) {
          paused = true;
          clearTimer();
          return false;
        }
      }
      return !cancelled && !paused;
    })().finally(() => { running = undefined; });
    return running;
  }
  return {
    changed() {
      clearTimer();
      if (!paused && !cancelled)
        timer = setTimeout(() => { void flush(); }, options.delay ?? 1200);
    },
    flush,
    pause() { paused = true; clearTimer(); },
    cancel() { cancelled = true; requested = false; clearTimer(); },
  };
}
