import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, fecha, fechaHora, JURISDICCIONES, type PasajeExpediente, type PasajePublico } from "../api";

const ROLES: Record<string, string> = {
  decision: "Decisión del tribunal", disidencia: "Disidencia", argumento_parte: "Argumento de una parte",
  sin_clasificar: "Sin clasificar",
};
const VIGENCIA: Record<string, string> = {
  sin_modificatorias: "ok", posible_cambio: "duda", derogada: "mal", no_verificable: "duda",
};

/** Marca la cita dentro del texto aunque difieran espacios y saltos de línea. */
export function resaltar(texto: string, cita?: string): ReactNode {
  const palabras = cita?.trim().split(/\s+/).filter(Boolean) ?? [];
  if (!palabras.length) return texto;
  const patron = new RegExp(palabras.map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+"));
  const m = patron.exec(texto);
  if (!m) return texto;
  return <>{texto.slice(0, m.index)}<mark>{m[0]}</mark>{texto.slice(m.index + m[0].length)}</>;
}

export default function PanelFuente({ bloqueId, cita, alCerrar }: { bloqueId: number; cita?: string; alCerrar: () => void }) {
  const [publico, setPublico] = useState<PasajePublico | null>(null);
  const [privado, setPrivado] = useState<PasajeExpediente | null>(null);
  const [error, setError] = useState("");
  const cerrar = useRef<HTMLButtonElement>(null);

  const cargar = () => {
    setError("");
    // Los pasajes del expediente llegan con id negativo para no confundirlos con normas.
    if (bloqueId < 0) api.get<PasajeExpediente>(`/api/expedientes/bloques/${-bloqueId}`).then(setPrivado, (e) => setError(e.message));
    else api.get<PasajePublico>(`/api/fuentes/bloques/${bloqueId}`).then(setPublico, (e) => setError(e.message));
  };
  useEffect(cargar, [bloqueId]);
  useEffect(() => {
    cerrar.current?.focus();
    const tecla = (e: KeyboardEvent) => e.key === "Escape" && alCerrar();
    addEventListener("keydown", tecla);
    return () => removeEventListener("keydown", tecla);
  }, [alCerrar]);

  const clasificar = async (rol: string) => {
    await api.post(`/api/fuentes/bloques/${bloqueId}/rol`, { rol }).catch((e) => setError(e.message));
    cargar();
  };

  return (
    <>
      <div className="velo" onClick={alCerrar} />
      <aside className="panel" role="dialog" aria-modal="true" aria-label="Fuente citada">
        <div className="fila entre">
          <span className="insignia acento">{bloqueId < 0 ? "Expediente" : "Fuente"}</span>
          <button ref={cerrar} className="secundario" onClick={alCerrar}>Cerrar</button>
        </div>
        {error && <p className="error">{error}</p>}

        {publico && (() => {
          const { fuente: f, copia: c, vigencia: v } = publico;
          return (
            <>
              <h2 style={{ marginTop: "1rem" }}>{f.titulo}</h2>
              <div className="fila">
                <span className={`insignia ${f.oficial ? "ok" : "duda"}`}>{f.oficial ? "Fuente oficial" : "No oficial"}</span>
                <span className="insignia">{f.tipo}</span>
                <span className={`insignia ${VIGENCIA[v.estado] ?? ""}`}>{v.estado.replace(/_/g, " ")}</span>
              </div>
              <p className="chico" style={{ marginTop: ".6rem" }}>{v.texto}</p>
              <dl className="ficha">
                <dt>Jurisdicción</dt><dd>{JURISDICCIONES[f.jurisdiccion] ?? f.jurisdiccion}</dd>
                {f.numero && <><dt>Número</dt><dd>{f.numero}</dd></>}
                {f.sitio && <><dt>Sitio</dt><dd>{f.sitio}</dd></>}
                {f.tribunal && <><dt>Tribunal</dt><dd>{f.tribunal}</dd></>}
                {f.caratula && <><dt>Carátula</dt><dd>{f.caratula}</dd></>}
                {f.fecha && <><dt>Fecha</dt><dd>{fecha(f.fecha)}</dd></>}
                <dt>Texto al</dt><dd>{c.texto_al ? fecha(c.texto_al) : "Sin dato: la vigencia no se puede verificar"}</dd>
                <dt>Copia del</dt><dd>{fechaHora(c.consultada_en)}</dd>
              </dl>
              {c.avisos.map((a) => <p key={a} className="chico suave">⚠ {a}</p>)}
              <h3>{publico.pasaje.articulo ? `Artículo ${publico.pasaje.articulo}` : "Pasaje"}</h3>
              <div className="texto-legal">
                {publico.articulo.map((b) => (
                  <span key={b.id}>{b.id === bloqueId ? resaltar(b.texto, cita) : b.texto}{"\n"}</span>
                ))}
              </div>
              {f.tipo === "fallo" && (
                <label style={{ marginTop: ".9rem" }}>
                  Qué parte del fallo es este pasaje
                  <select value={publico.pasaje.rol} onChange={(e) => clasificar(e.target.value)}>
                    {Object.entries(ROLES).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
                  </select>
                </label>
              )}
              <p style={{ marginTop: "1rem" }}>
                <a className="boton secundario" href={`/api/fuentes/copias/${c.id}/archivo`} download>Descargar la copia guardada</a>
                {f.url && <> <a href={f.url} target="_blank" rel="noreferrer noopener">Ver en el sitio original</a></>}
              </p>
            </>
          );
        })()}

        {privado && (
          <>
            <h2 style={{ marginTop: "1rem" }}>{privado.documento.nombre}</h2>
            <p className="suave chico">Expediente: {privado.expediente.caratula}{privado.pasaje.pagina ? ` · página ${privado.pasaje.pagina}` : ""}</p>
            {privado.documento.origen === "transcripcion" && (
              <p className="error">Transcripción automática: verificá contra la grabación antes de usarla.</p>
            )}
            <div className="texto-legal">{resaltar(privado.pasaje.texto, cita)}</div>
            <p style={{ marginTop: "1rem" }}>
              <a className="boton secundario" href={`/api/expedientes/documentos/${privado.documento.id}/archivo`} download>Descargar el documento</a>
            </p>
          </>
        )}
      </aside>
    </>
  );
}
