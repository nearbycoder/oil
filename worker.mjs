import { createEngine } from "./engine.mjs?v=839622da20ec";
const engine = fetch("./oil.wasm?v=839622da20ec")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
