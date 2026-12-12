import { createEngine } from "./engine.mjs?v=9ec3795f7bbc";
const engine = fetch("./oil.wasm?v=9ec3795f7bbc")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
