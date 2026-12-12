import { createEngine } from "./engine.mjs?v=77dbeced14d7";
const engine = fetch("./oil.wasm?v=77dbeced14d7")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
