import { createEngine } from "./engine.mjs?v=935335996912";
const engine = fetch("./oil.wasm?v=935335996912")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
