import { createEngine } from "./engine.mjs?v=335f9f8e4d22";
const engine = fetch("./oil.wasm?v=335f9f8e4d22")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
