import { createEngine } from "./engine.mjs?v=eee5fa0abef3";
const engine = fetch("./oil.wasm?v=eee5fa0abef3")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
