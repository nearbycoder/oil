import { createEngine } from "./engine.mjs?v=b9a0b81f89b5";
const engine = fetch("./oil.wasm?v=b9a0b81f89b5")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
