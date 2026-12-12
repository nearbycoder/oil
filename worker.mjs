import { createEngine } from "./engine.mjs?v=bdf6d0c09b83";
const engine = fetch("./oil.wasm?v=bdf6d0c09b83")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
