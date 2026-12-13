import { createEngine } from "./engine.mjs?v=73021997d430";
const engine = fetch("./oil.wasm?v=73021997d430")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
