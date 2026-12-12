import { createEngine } from "./engine.mjs?v=a836c90e1212";
const engine = fetch("./oil.wasm?v=a836c90e1212")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
