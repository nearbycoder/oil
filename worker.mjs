import { createEngine } from "./engine.mjs?v=7dd04cad7318";
const engine = fetch("./oil.wasm?v=7dd04cad7318")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
