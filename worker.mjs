import { createEngine } from "./engine.mjs?v=cfb440d65711";
const engine = fetch("./oil.wasm?v=cfb440d65711")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
