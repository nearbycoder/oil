import { createEngine } from "./engine.mjs?v=a65b0962eb2c";
const engine = fetch("./oil.wasm?v=a65b0962eb2c")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
