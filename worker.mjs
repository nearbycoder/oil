import { createEngine } from "./engine.mjs?v=50e0a31f83ff";
const engine = fetch("./oil.wasm?v=50e0a31f83ff")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
