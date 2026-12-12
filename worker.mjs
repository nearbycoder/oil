import { createEngine } from "./engine.mjs?v=07b14d6ead15";
const engine = fetch("./oil.wasm?v=07b14d6ead15")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
