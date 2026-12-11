import { createEngine } from "./engine.mjs?v=22121ac23f11";
const engine = fetch("./oil.wasm?v=22121ac23f11")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
