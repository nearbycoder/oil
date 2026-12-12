import { createEngine } from "./engine.mjs?v=3f0246f0223b";
const engine = fetch("./oil.wasm?v=3f0246f0223b")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
