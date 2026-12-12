import { createEngine } from "./engine.mjs?v=967db0a8d8e8";
const engine = fetch("./oil.wasm?v=967db0a8d8e8")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
