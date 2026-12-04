import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Encabezado } from "@/components/pagina";
import { api, type Chat as TChat, type MensajeChat } from "../api";

const PAGINA = 300;
const COLORES = 6;

const dia = (iso: string | null) =>
  iso ? new Date(`${iso}Z`).toLocaleDateString("es-AR", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }) : "Sin fecha";
const hora = (iso: string | null) =>
  iso ? new Date(`${iso}Z`).toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) : "";
/** El texto guardado empieza con "[fecha] Autor: ": en pantalla se muestra solo el mensaje. */
const cuerpo = (m: MensajeChat) => m.texto.replace(/^\[[^\]]+\]\s*/, "").replace(m.autor ? `${m.autor}: ` : /^Aviso de WhatsApp: /, "");

export default function Chat({ documentoId }: { documentoId: string }) {
  const [chat, setChat] = useState<TChat | null>(null);
  const [mensajes, setMensajes] = useState<MensajeChat[]>([]);
  const [autor, setAutor] = useState("");
  const [buscar, setBuscar] = useState("");
  const [filtro, setFiltro] = useState("");
  const [error, setError] = useState("");

  const cargar = useCallback(async (desde: number) => {
    try {
      const q = new URLSearchParams({ desde: String(desde), limite: String(PAGINA), autor, buscar: filtro });
      const r = await api.get<TChat>(`/api/expedientes/documentos/${documentoId}/mensajes?${q}`);
      setChat(r);
      setMensajes((v) => (desde === 0 ? r.mensajes : [...v, ...r.mensajes]));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [documentoId, autor, filtro]);
  useEffect(() => { cargar(0); }, [cargar]);

  if (!chat) return error ? <p className="error">{error}</p> : <p className="suave">Cargando…</p>;
  // El primero que más escribe va a la derecha; el resto, a la izquierda, cada uno con su color.
  const orden = chat.participantes.map((p) => p.autor);
  const color = (a: string | null) => (a ? orden.indexOf(a) % COLORES : -1);
  const grupos: [string, MensajeChat[]][] = [];
  for (const m of mensajes) {
    const d = dia(m.fecha);
    if (grupos.length && grupos[grupos.length - 1][0] === d) grupos[grupos.length - 1][1].push(m);
    else grupos.push([d, [m]]);
  }

  return (
    <>
      <Encabezado volver={{ texto: "Volver" }} rotulo="Chat de WhatsApp" titulo={chat.documento.nombre}
                  descripcion={chat.documento.avisos.join(" · ")} />
      <div className="tarjeta apilado">
        <div className="fila">
          <button className={autor ? "secundario chico" : "chico"} onClick={() => setAutor("")}>Todos</button>
          {chat.participantes.map((p) => (
            <button key={p.autor} className={`chico ${autor === p.autor ? "" : "secundario"}`} onClick={() => setAutor(p.autor)}>
              <span className={`punto c${color(p.autor)}`} />{p.autor} · {p.mensajes}
            </button>
          ))}
        </div>
        <form className="fila" onSubmit={(e: FormEvent) => { e.preventDefault(); setFiltro(buscar); }}>
          <input style={{ flex: 1 }} value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="Buscar en el chat" aria-label="Buscar en el chat" />
          <button className="secundario">Buscar</button>
          {filtro && <button type="button" className="texto" onClick={() => { setBuscar(""); setFiltro(""); }}>Limpiar</button>}
        </form>
        <p className="suave chico" style={{ margin: 0 }}>{chat.total} mensajes{autor || filtro ? " con este filtro" : ""}.</p>
      </div>

      <div className="chat">
        {grupos.map(([d, ms]) => (
          <section key={d}>
            <div className="chat-dia">{d}</div>
            {ms.map((m) => (
              <div key={m.id} className={`globo ${m.autor === null ? "sistema" : color(m.autor) === 0 ? "propio" : ""} c${color(m.autor)}`}>
                {m.autor && <div className="autor">{m.autor}</div>}
                <div className="texto-globo">{cuerpo(m)}</div>
                <div className="hora">{hora(m.fecha)}</div>
              </div>
            ))}
          </section>
        ))}
        {mensajes.length < chat.total && (
          <p style={{ textAlign: "center" }}><button className="secundario" onClick={() => cargar(mensajes.length)}>Ver más mensajes</button></p>
        )}
      </div>
    </>
  );
}
