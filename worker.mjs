import { createEngine } from "./engine.mjs?v=e6f9d87b5101";
const engine = fetch("./oil.wasm?v=e6f9d87b5101")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
