import { createEngine } from "./engine.mjs?v=f61f44cf37d7";
const engine = fetch("./oil.wasm?v=f61f44cf37d7")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
