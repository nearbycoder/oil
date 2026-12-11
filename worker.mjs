import { createEngine } from "./engine.mjs?v=1402eae56b14";
const engine = fetch("./oil.wasm?v=1402eae56b14")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
