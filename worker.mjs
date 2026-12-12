import { createEngine } from "./engine.mjs?v=7f8c078f3cdf";
const engine = fetch("./oil.wasm?v=7f8c078f3cdf")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
