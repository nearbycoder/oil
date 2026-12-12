import { createEngine } from "./engine.mjs?v=f308e0c5bd88";
const engine = fetch("./oil.wasm?v=f308e0c5bd88")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
