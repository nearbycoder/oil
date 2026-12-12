import { createEngine } from "./engine.mjs?v=ad353990c5f2";
const engine = fetch("./oil.wasm?v=ad353990c5f2")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
