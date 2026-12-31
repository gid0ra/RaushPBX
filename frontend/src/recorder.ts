/** Records the microphone as a WAV file, so that the server needs no format of its own for it and
 *  the panel's security header stays as it is. The microphone is in use only while recording. */

export type MicProblem = "insecure" | "missing" | "refused" | "failed";
export type Recorder = { stop: () => Promise<File>; cancel: () => void };

export function micAvailable(): boolean {
  return window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
}

export function micProblem(error: unknown): MicProblem {
  const name = error instanceof DOMException ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "refused";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "missing";
  return "failed";
}

export async function record(): Promise<Recorder> {
  const stream = await navigator.mediaDevices.getUserMedia({
    // The server makes the loudness equal; automatic gain would change it in the middle of a word.
    audio: { channelCount: 1, echoCancellation: false, noiseSuppression: true, autoGainControl: false },
  });
  const release = () => stream.getTracks().forEach((track) => track.stop());
  try {
    const recorder = new MediaRecorder(stream);
    const parts: Blob[] = [];
    recorder.ondataavailable = (e) => parts.push(e.data);
    const ended = new Promise<void>((resolve) => {
      recorder.onstop = () => {
        release();
        resolve();
      };
    });
    const end = () => {
      if (recorder.state !== "inactive") recorder.stop();
    };
    recorder.start();
    return {
      stop: async () => {
        end();
        await ended;
        return toWav(await new Blob(parts, { type: recorder.mimeType }).arrayBuffer());
      },
      cancel: end,
    };
  } catch (error) {
    release();
    throw error;
  }
}

async function toWav(data: ArrayBuffer): Promise<File> {
  const context = new AudioContext();
  try {
    const audio = await context.decodeAudioData(data);
    return new File([wav(audio.getChannelData(0), audio.sampleRate)], "microphone.wav", { type: "audio/wav" });
  } finally {
    void context.close();
  }
}

/** 16 bit, one channel. */
export function wav(samples: Float32Array, rate: number): ArrayBuffer {
  const out = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at: number, s: string) => [...s].forEach((c, i) => out.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  out.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVEfmt ");
  out.setUint32(16, 16, true);
  out.setUint16(20, 1, true);
  out.setUint16(22, 1, true);
  out.setUint32(24, rate, true);
  out.setUint32(28, rate * 2, true);
  out.setUint16(32, 2, true);
  out.setUint16(34, 16, true);
  text(36, "data");
  out.setUint32(40, samples.length * 2, true);
  samples.forEach((x, i) => out.setInt16(44 + i * 2, Math.round(Math.max(-1, Math.min(1, x)) * 32767), true));
  return out.buffer as ArrayBuffer;
}
