import { createEngine } from "./engine.mjs?v=a65a881d84e6";
const engine = fetch("./oil.wasm?v=a65a881d84e6")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
