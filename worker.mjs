import { createEngine } from "./engine.mjs?v=ce202e53496f";
const engine = fetch("./oil.wasm?v=ce202e53496f")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
