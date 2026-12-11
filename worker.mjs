import { createEngine } from "./engine.mjs?v=51e60ab089c2";
const engine = fetch("./oil.wasm?v=51e60ab089c2")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
