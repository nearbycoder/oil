import { createEngine } from "./engine.mjs?v=59a445785a6e";
const engine = fetch("./oil.wasm?v=59a445785a6e")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
