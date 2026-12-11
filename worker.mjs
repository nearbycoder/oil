import { createEngine } from "./engine.mjs?v=ff195601d4a9";
const engine = fetch("./oil.wasm?v=ff195601d4a9")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
