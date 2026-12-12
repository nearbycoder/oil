import { createEngine } from "./engine.mjs?v=d511d75b8c2d";
const engine = fetch("./oil.wasm?v=d511d75b8c2d")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
