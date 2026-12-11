import { createEngine } from "./engine.mjs?v=2c2f3ece5aea";
const engine = fetch("./oil.wasm?v=2c2f3ece5aea")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
