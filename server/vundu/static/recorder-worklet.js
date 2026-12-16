// Passes the microphone's raw samples (float32, one array per channel) to the page.
class VunduRecorder extends AudioWorkletProcessor {
  process(inputs) {
    const input = inputs[0];
    if (input && input.length) this.port.postMessage(input.map(ch => ch.slice(0)));
    return true;
  }
}
registerProcessor("vundu-recorder", VunduRecorder);
