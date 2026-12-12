import { createEngine } from "./engine.mjs?v=c1368406e842";
const engine = fetch("./oil.wasm?v=c1368406e842")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
