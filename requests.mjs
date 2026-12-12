// Keep independent histories for tool and compiler plots. Share pending
// requests when a reader moves back and forth on a slow connection.
export function onDemand(load, { pending, display, failed }) {
  const cache = new Map();
  let latest = 0;
  return async (index) => {
    const request = ++latest;
    pending(index);
    let data = cache.get(index);
    if (!data) {
      data = Promise.resolve().then(() => load(index));
      cache.set(index, data);
    }
    try {
      const result = await data;
      if (request === latest) display(index, result);
    } catch {
      // A failed fetch or an invalid plot must be retriable.
      if (cache.get(index) === data) cache.delete(index);
      if (request === latest) failed(index);
    }
  };
}
