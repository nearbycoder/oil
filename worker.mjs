import { createEngine } from "./engine.mjs?v=23ca7cf19450";
const engine = fetch("./oil.wasm?v=23ca7cf19450")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
