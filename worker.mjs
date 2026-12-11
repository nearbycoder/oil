import { createEngine } from "./engine.mjs?v=a7fdbfe8cbcb";
const engine = fetch("./oil.wasm?v=a7fdbfe8cbcb")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
