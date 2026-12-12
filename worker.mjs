import { createEngine } from "./engine.mjs?v=7f026d6d6b21";
const engine = fetch("./oil.wasm?v=7f026d6d6b21")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
