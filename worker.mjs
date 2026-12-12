import { createEngine } from "./engine.mjs?v=365b576585e6";
const engine = fetch("./oil.wasm?v=365b576585e6")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
