import { createEngine } from "./engine.mjs?v=01f5b8fe2bc1";
const engine = fetch("./oil.wasm?v=01f5b8fe2bc1")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
