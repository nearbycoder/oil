import { createEngine } from "./engine.mjs?v=fd277dd7c1c9";
const engine = fetch("./oil.wasm?v=fd277dd7c1c9")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
