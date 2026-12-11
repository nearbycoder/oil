import { createEngine } from "./engine.mjs?v=a67149ac22ca";
const engine = fetch("./oil.wasm?v=a67149ac22ca")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
