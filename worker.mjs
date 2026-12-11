import { createEngine } from "./engine.mjs?v=3d549b91c468";
const engine = fetch("./oil.wasm?v=3d549b91c468")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
