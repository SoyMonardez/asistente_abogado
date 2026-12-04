import { useEffect, useState } from "react";
import { api, type Resultado } from "../api";
import { useApp } from "../App";
import { MencionFuente } from "@/components/mencion-fuente";

/** Bloques de una respuesta: lo aprobado con sus citas, secciones, incertidumbres y preguntas del asistente. */
export default function Respuesta({ r, aviso = true }: { r: Resultado; aviso?: boolean }) {
  const { verFuente } = useApp();
  const porId = new Map(r.afirmaciones.map((a) => [a.id, a]));
  return (
    <div className="respuesta">
      {r.respuesta.map((b, i) => {
        if (b.clase === "transicion") return <div key={i} className="transicion">{b.texto}</div>;
        if (b.clase === "seccion") return <h3 key={i} className="seccion-respuesta">{b.texto}</h3>;
        if (b.clase === "pendiente") return <div key={i} className="bloque pendiente">{b.texto}</div>;
        return (
          <div key={i} className={`bloque ${b.clase}`}>
            {b.texto}
            {(porId.get(b.claim_id ?? "")?.citas ?? []).map((c, j) => (
              <MencionFuente key={j} bloqueId={c.bloque_id} cita={c.texto} onAbrir={() => verFuente(c.bloque_id, c.texto)} />
            ))}
          </div>
        );
      })}
      {aviso && r.simulado && <p className="aviso-simulado">Respuesta simulada: copia pasajes literales para probar el sistema.</p>}
    </div>
  );
}

/** Botón para escuchar una respuesta ya terminada. Con `auto`, la reproduce apenas está lista.
 *  El audio llega en streaming: empieza a sonar con el primer trozo, sin esperar a que esté entero. */
export function Escuchar({ trabajoId, auto = false }: { trabajoId: string; auto?: boolean }) {
  const [audio, setAudio] = useState<string | null>(null);
  const [sonando, setSonando] = useState(false);
  const [error, setError] = useState("");
  const pedir = () => {
    setError("");
    setSonando(false);
    setAudio(`/api/investigaciones/${trabajoId}/voz`);
  };
  // El reproductor no dice por qué falló: el pedido entero trae el motivo (o el audio, si fue un corte).
  const fallo = async () => {
    if (!audio || audio.startsWith("blob:")) {
      setAudio(null);
      return setError("No se pudo reproducir el audio.");
    }
    try {
      setAudio(URL.createObjectURL(await api.binario(`/api/investigaciones/${trabajoId}/voz`)));
    } catch (e) {
      setAudio(null);
      setError((e as Error).message);
    }
  };
  useEffect(() => { if (auto) pedir(); }, [auto, trabajoId]);
  useEffect(() => () => { if (audio?.startsWith("blob:")) URL.revokeObjectURL(audio); }, [audio]);
  return (
    <div className="flex items-center gap-3">
      {!audio && <button className="secundario chico" onClick={pedir}>Escuchar</button>}
      {audio && <audio src={audio} controls autoPlay onPlaying={() => setSonando(true)} onError={() => void fallo()} />}
      {audio && !sonando && <span className="text-sm text-muted-foreground">Preparando audio…</span>}
      {error && <p className="error chico">{error}</p>}
    </div>
  );
}
