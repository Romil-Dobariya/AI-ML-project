/* AudioWorkletProcessor for low-latency 16kHz PCM16 microphone streaming */

class Pcm16CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buffer = [];
    this._targetRate = 16000;
    this._chunkSamples = 1600; // 100ms chunks at 16kHz
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }

    const channel = input[0];
    const ratio = sampleRate / this._targetRate;
    let sumSq = 0;

    if (ratio <= 1.01) {
      for (let i = 0; i < channel.length; i++) {
        const s = channel[i];
        sumSq += s * s;
        this._buffer.push(s);
      }
    } else {
      const outLen = Math.floor(channel.length / ratio);
      for (let i = 0; i < outLen; i++) {
        const idx = Math.min(channel.length - 1, Math.floor(i * ratio));
        const s = channel[idx];
        sumSq += s * s;
        this._buffer.push(s);
      }
    }

    const rms = Math.sqrt(sumSq / Math.max(1, channel.length));

    while (this._buffer.length >= this._chunkSamples) {
      const slice = this._buffer.splice(0, this._chunkSamples);
      const pcm = new Int16Array(slice.length);
      for (let i = 0; i < slice.length; i++) {
        const clamped = Math.max(-1, Math.min(1, slice[i]));
        pcm[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
      }
      this.port.postMessage({ pcm: pcm.buffer, rms }, [pcm.buffer]);
    }

    return true;
  }
}

registerProcessor('pcm16-capture-processor', Pcm16CaptureProcessor);
