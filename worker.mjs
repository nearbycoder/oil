import { createEngine } from "./engine.mjs?v=59c8dece2fe2";
const engine = fetch("./oil.wasm?v=59c8dece2fe2")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
