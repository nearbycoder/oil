import { createEngine } from "./engine.mjs?v=23def6998638";
const engine = fetch("./oil.wasm?v=23def6998638")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
