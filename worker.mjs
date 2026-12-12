import { createEngine } from "./engine.mjs?v=0d56f999b622";
const engine = fetch("./oil.wasm?v=0d56f999b622")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
