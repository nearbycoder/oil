import { createEngine } from "./engine.mjs?v=048f3c538ccd";
const engine = fetch("./oil.wasm?v=048f3c538ccd")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
