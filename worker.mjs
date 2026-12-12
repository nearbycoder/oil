import { createEngine } from "./engine.mjs?v=ce00dac7259b";
const engine = fetch("./oil.wasm?v=ce00dac7259b")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
