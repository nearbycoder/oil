import { createEngine } from "./engine.mjs?v=1462112ec78c";
const engine = fetch("./oil.wasm?v=1462112ec78c")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
