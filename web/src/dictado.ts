// Dictado en vivo: mientras se habla, el texto aparece palabra por palabra, con comas, puntos y signos.
// Cada ~0,7 s se manda lo grabado hasta ese momento y el reconocedor (Parakeet, en el servidor) rehace el texto
// con más contexto: así se corrige solo. Al terminar, la versión final pasa por el afinado y reemplaza a la provisoria.
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { transcribir } from "./voz";

export type EstadoDictado = "quieto" | "abriendo" | "dictando" | "cerrando";

const TIPOS = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];

export function useDictado(alTerminar: (texto: string) => void) {
  const [estado, setEstado] = useState<EstadoDictado>("quieto");
  const [interino, setInterino] = useState("");
  const [error, setError] = useState("");
  const rec = useRef<MediaRecorder | null>(null);
  const partes = useRef<Blob[]>([]);
  const reloj = useRef<number | undefined>(undefined);
  const sesion = useRef(0);
  const parciales = useRef(true);
  const terminar = useRef(alTerminar);
  terminar.current = alTerminar;

  const soltar = () => {
    clearInterval(reloj.current);
    rec.current?.stream.getTracks().forEach((t) => t.stop());
    rec.current = null;
  };
  useEffect(() => () => { sesion.current++; soltar(); }, []);

  const empezar = async () => {
    if (estado !== "quieto") return;
    const n = ++sesion.current;
    setError("");
    setInterino("");
    setEstado("abriendo");
    void api.post<{ parciales?: boolean }>("/api/voz/preparar")
      .then((r) => { parciales.current = r.parciales !== false; }, () => { parciales.current = false; });
    let flujo: MediaStream | undefined;
    try {
      flujo = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (n !== sesion.current) return flujo.getTracks().forEach((t) => t.stop());
      const tipo = TIPOS.find((t) => MediaRecorder.isTypeSupported(t));
      const r = new MediaRecorder(flujo, tipo ? { mimeType: tipo } : undefined);
      partes.current = [];
      r.ondataavailable = (e) => { if (e.data.size) partes.current.push(e.data); };
      r.start(250);
      rec.current = r;
      setEstado("dictando");
      const inicio = performance.now();
      let enCurso = false, ultimo = 0;
      reloj.current = window.setInterval(async () => {
        const ahora = performance.now();
        if (!parciales.current || enCurso || !partes.current.length || ahora - inicio < 600 || ahora - ultimo < 650) return;
        if (ahora - inicio > 120000) return; // después de dos minutos, solo el texto final
        enCurso = true;
        try {
          const datos = new FormData();
          datos.append("archivo", new Blob(partes.current, { type: r.mimeType }), "parcial.webm");
          const p = await api.post<{ texto: string }>("/api/voz/turno?parcial=true", datos);
          if (n === sesion.current && rec.current === r && p.texto) setInterino(p.texto);
        } catch { /* si un parcial se pierde, el texto final igual llega */ }
        finally { enCurso = false; ultimo = performance.now(); }
      }, 100);
    } catch {
      flujo?.getTracks().forEach((t) => t.stop());
      if (n === sesion.current) {
        setEstado("quieto");
        setError("No se pudo usar el micrófono. Revisá el permiso del navegador.");
      }
    }
  };

  const parar = async () => {
    const r = rec.current;
    if (!r || estado !== "dictando") return;
    const n = sesion.current;
    clearInterval(reloj.current);
    setEstado("cerrando");
    const audio = await new Promise<Blob>((listo) => {
      r.onstop = () => listo(new Blob(partes.current, { type: r.mimeType }));
      r.stop();
    });
    soltar();
    try {
      const t = await transcribir(audio, () => n === sesion.current);
      if (n !== sesion.current) return;
      if (t?.texto?.trim()) terminar.current(t.texto.trim());
      else setError("No se escuchó nada. Probá de nuevo, más cerca del micrófono.");
    } catch (e) {
      if (n === sesion.current) setError((e as Error).message);
    } finally {
      if (n === sesion.current) {
        setInterino("");
        setEstado("quieto");
      }
    }
  };

  const cancelar = () => {
    sesion.current++;
    soltar();
    setInterino("");
    setEstado("quieto");
  };

  return { estado, interino, error, empezar, parar, cancelar };
}

/** Muestra un texto que se va completando palabra por palabra, como si se escribiera en vivo.
 *  Si el reconocedor corrige algo de lo ya mostrado, retrocede hasta lo que sigue igual y continúa. */
export function useRevelado(objetivo: string, paso = 40) {
  const [mostrado, setMostrado] = useState(objetivo);
  const actual = useRef(objetivo);
  useEffect(() => {
    let k = 0;
    const previo = actual.current;
    while (k < previo.length && k < objetivo.length && previo[k] === objetivo[k]) k++;
    actual.current = objetivo.slice(0, k);
    setMostrado(actual.current);
    if (k >= objetivo.length) return;
    const t = window.setInterval(() => {
      const resto = objetivo.slice(actual.current.length);
      const palabra = resto.match(/^\s*\S+/)?.[0] ?? resto;
      actual.current += palabra;
      setMostrado(actual.current);
      if (actual.current.length >= objetivo.length) clearInterval(t);
    }, paso);
    return () => clearInterval(t);
  }, [objetivo, paso]);
  return mostrado;
}
