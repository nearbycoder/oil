import { createEngine } from "./engine.mjs?v=a256e5b76828";
const engine = fetch("./oil.wasm?v=a256e5b76828")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
