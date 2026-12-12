import { createEngine } from "./engine.mjs?v=f03ddf779dbc";
const engine = fetch("./oil.wasm?v=f03ddf779dbc")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
