import { createEngine } from "./engine.mjs?v=1014e3fbb61f";
const engine = fetch("./oil.wasm?v=1014e3fbb61f")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
