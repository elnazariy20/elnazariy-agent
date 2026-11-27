// Ovoz: mikrofon (server yozadi va matnga aylantiradi) va ovozli javob (server WAV yasaydi).
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

export interface MicState {
  state: "idle" | "loading" | "listening" | "transcribing";
  available: boolean;
  problem: string;
  level: number;
  seconds: number;
  ready: boolean; // nutq modeli videokartaga yuklandi
  ttsAvailable: boolean;
}

const INITIAL: MicState = { state: "idle", available: false, problem: "", level: 0, seconds: 0, ready: false, ttsAvailable: false };

interface Status {
  state: MicState["state"]; available: boolean; problem: string; level: number; seconds: number; ready: boolean;
  error: string; tts_available: boolean; tts_problem: string;
}

/** Mikrofon tugmasi: bosish → yoqish; yana bosish → to'xtatib matnni onText ga beradi. */
export function useMic(onText: (text: string) => void, onError: (msg: string) => void) {
  const [mic, setMic] = useState<MicState>(INITIAL);
  const poll = useRef<number | null>(null);

  const apply = (s: Status) => setMic({
    state: s.state, available: s.available, problem: s.problem, level: s.level, seconds: s.seconds, ready: s.ready,
    ttsAvailable: s.tts_available,
  });
  const refresh = useCallback(() => api<Status>("/api/voice/status").then(apply).catch(() => {}), []);
  useEffect(() => { refresh(); }, [refresh]);

  const stopPolling = () => { if (poll.current) { clearInterval(poll.current); poll.current = null; } };
  useEffect(() => stopPolling, []);

  const toggle = async () => {
    if (mic.state === "idle") {
      setMic((m) => ({ ...m, state: "loading" }));
      try {
        apply(await api<Status>("/api/voice/start", { method: "POST" }));
        poll.current = window.setInterval(refresh, 150);
      } catch (e) {
        onError((e as Error).message);
        refresh();
      }
    } else if (mic.state === "listening") {
      stopPolling();
      setMic((m) => ({ ...m, state: "transcribing", level: 0 }));
      try {
        const r = await api<{ text: string; error: string }>("/api/voice/stop", { method: "POST" });
        if (r.error) onError(r.error);
        else if (r.text) onText(r.text);
        else onError("Nutq eshitilmadi — mikrofonga yaqinroq gapirib, qayta urinib koʻring");
      } catch (e) {
        onError((e as Error).message);
      }
      refresh();
    }
  };

  const cancel = async () => {
    stopPolling();
    await api("/api/voice/cancel", { method: "POST" }).catch(() => {});
    refresh();
  };

  return { mic, toggle, cancel, refresh };
}

/** Javobni ovozda o'qish. Bir vaqtda bitta audio; qayta bosish — to'xtatish. */
export function useSpeaker(onError: (msg: string) => void) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null); // o'qilayotgan xabar kaliti
  const [loading, setLoading] = useState<string | null>(null);

  const stop = () => {
    audio.current?.pause();
    audio.current = null;
    setPlaying(null);
  };

  const speak = async (key: string, text: string) => {
    if (playing === key || loading === key) { stop(); setLoading(null); return; }
    stop();
    setLoading(key);
    try {
      const r = await fetch("/api/tts", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Xato ${r.status}`);
      const url = URL.createObjectURL(await r.blob());
      const a = new Audio(url);
      audio.current = a;
      a.onended = () => { URL.revokeObjectURL(url); if (audio.current === a) stop(); };
      setPlaying(key);
      await a.play();
    } catch (e) {
      onError(`Ovozli javob: ${(e as Error).message}`);
      stop();
    } finally {
      setLoading(null);
    }
  };

  return { speak, stop, playing, loading };
}
