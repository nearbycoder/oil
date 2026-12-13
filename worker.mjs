import { createEngine } from "./engine.mjs?v=2b93580d0860";
const engine = fetch("./oil.wasm?v=2b93580d0860")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
