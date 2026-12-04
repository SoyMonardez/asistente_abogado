import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  api, fecha, fechaHora, JURISDICCIONES, nuevaClave, type Conversacion, type DetalleExpediente, type DocumentoExp,
  type ItemInvestigacion, type ResumenSubida,
} from "../api";
import { ir } from "../ruta";
import { resumenSubida } from "../componentes/Compositor";
import { NuevoEvento, TIPOS_AGENDA } from "./Agenda";
import { useApp } from "../App";
import { motion } from "motion/react";
import {
  Archive, AudioLines, FileText, Image as ImagenIcono, MessageCircle, MessagesSquare, Plus, ScanText, Sparkles, UploadCloud,
} from "lucide-react";
import { Encabezado } from "@/components/pagina";
import { cn } from "@/lib/utils";

function IconoArchivo({ doc }: { doc: DocumentoExp }) {
  const Icono = doc.formato === "whatsapp" ? MessageCircle : doc.origen === "transcripcion" ? AudioLines
    : doc.origen === "lectura_ia" ? ScanText : doc.formato === "imagen" ? ImagenIcono : FileText;
  return <Icono className="size-4" aria-hidden="true" />;
}

const ESTADO: Record<string, string> = {
  pendiente: "Esperando turno", en_curso: "En curso…", completado: "Lista", fallido: "Falló", cancelado: "Cancelada",
};
const ENFOQUE = "Analizá el caso completo: qué pasó y cuándo, quién dijo qué, puntos débiles, prueba con la que se cuenta y cómo se puede reclamar o apelar.";
const enMarcha = (e?: string) => e === "pendiente" || e === "en_curso";

export default function Expediente({ id }: { id: string }) {
  const { version } = useApp();
  const [d, setD] = useState<DetalleExpediente | null>(null);
  const [analisis, setAnalisis] = useState<ItemInvestigacion[]>([]);
  const [convs, setConvs] = useState<Conversacion[]>([]);
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState<{ texto: string; detalles: string[] } | null>(null);
  const [nota, setNota] = useState("");
  const [subiendo, setSubiendo] = useState(false);
  const [arrastrando, setArrastrando] = useState(false);
  const [enfoque, setEnfoque] = useState(ENFOQUE);
  const [claveAnalisis, setClaveAnalisis] = useState(nuevaClave);

  const cargar = useCallback(() => api.get<DetalleExpediente>(`/api/expedientes/${id}`).then(setD, (e) => setError(e.message)), [id]);
  useEffect(() => {
    cargar();
    api.get<ItemInvestigacion[]>("/api/investigaciones")
      .then((l) => setAnalisis(l.filter((x) => x.expediente_id === id && x.modo === "analizar")), () => {});
    api.get<Conversacion[]>(`/api/conversaciones?expediente_id=${id}`).then(setConvs, () => {});
  }, [cargar, id, version]);
  // Mientras haya lecturas o transcripciones en curso, se actualiza solo.
  const esperando = d && (d.grabaciones.some((g) => enMarcha(g.trabajo?.estado)) || d.documentos.some((x) => enMarcha(x.lectura?.estado)));
  useEffect(() => {
    if (!esperando) return;
    const t = setInterval(cargar, 3000);
    return () => clearInterval(t);
  }, [esperando, cargar]);

  // Caso sin nombre con archivos: la IA lo nombra en segundo plano.
  const sinNombre = ["Caso nuevo", "Proyecto nuevo"].includes(d?.expediente.caratula ?? "") && (d?.documentos.length ?? 0) > 0;
  useEffect(() => {
    if (!sinNombre) return;
    let n = 0;
    const t = setInterval(() => { if (++n > 15) clearInterval(t); cargar(); }, 3000);
    return () => clearInterval(t);
  }, [sinNombre, cargar]);

  const subir = async (lista: FileList | null) => {
    if (!lista?.length) return;
    setError("");
    setAviso(null);
    setSubiendo(true);
    const datos = new FormData();
    for (const f of Array.from(lista)) datos.append("archivos", f, f.name);
    try {
      const r = await api.post<ResumenSubida>(`/api/expedientes/${id}/archivos`, datos);
      setAviso({ texto: resumenSubida(r), detalles: r.avisos });
      cargar();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubiendo(false);
    }
  };
  const leer = async (docs: DocumentoExp[]) => {
    setError("");
    for (const doc of docs) await api.post(`/api/expedientes/documentos/${doc.id}/leer`).catch((e) => setError(e.message));
    cargar();
  };
  const analizar = async (e: FormEvent) => {
    e.preventDefault();
    try {
      // El análisis se abre como un chat del caso: ahí se puede repreguntar sobre lo que encontró.
      const c = await api.post<Conversacion>("/api/conversaciones", { expediente_id: id });
      await api.post(`/api/conversaciones/${c.id}/preguntas`, { texto: enfoque, modo: "analizar", clave: claveAnalisis });
      setClaveAnalisis(nuevaClave());
      ir("conversaciones", c.id);
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const conversar = async () => {
    try {
      const c = await api.post<Conversacion>("/api/conversaciones", { expediente_id: id });
      ir("conversaciones", c.id);
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const agregarNota = async (e: FormEvent) => {
    e.preventDefault();
    await api.post(`/api/expedientes/${id}/notas`, { texto: nota }).then(() => { setNota(""); cargar(); }, (err) => setError(err.message));
  };
  const marcar = (vid: string, hecho: boolean) => api.post(`/api/agenda/${vid}/hecho`, { hecho }).then(cargar, (e) => setError(e.message));
  const archivar = (estado: string) => api.patch(`/api/expedientes/${id}`, { estado }).then(cargar, (e) => setError(e.message));

  if (!d) return error ? <p className="error">{error}</p> : <p className="suave">Cargando…</p>;
  const x = d.expediente;
  const leidos = new Set(d.documentos.filter((doc) => doc.origen === "lectura_ia").map((doc) => doc.deriva_de));
  const hijos = (padre: string) => d.documentos.filter((doc) => doc.deriva_de === padre);
  const principales = d.documentos.filter((doc) => !doc.deriva_de);
  const tieneTexto = d.documentos.some((doc) => doc.bloques > 0);

  const fila = (doc: DocumentoExp) => {
    const sinLeer = (doc.formato === "imagen" || (doc.formato === "pdf" && doc.bloques === 0)) && !leidos.has(doc.id);
    return (
      <li key={doc.id} className="fila entre" style={{ flexWrap: "nowrap" }}>
        <span className="fila" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
          {doc.formato === "imagen" ? <img className="miniatura" src={`/api/expedientes/documentos/${doc.id}/archivo`} alt="" loading="lazy" /> : (
            <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-muted text-accent-pro">
              <IconoArchivo doc={doc} />
            </span>
          )}
          <span>
            <span className="titulo">{doc.nombre}</span>{" "}
            {doc.formato === "whatsapp" && <span className="insignia acento">Chat de WhatsApp</span>}
            {doc.origen === "transcripcion" && <span className="insignia duda">Transcripción automática</span>}
            {doc.origen === "lectura_ia" && <span className="insignia duda">Lectura con IA</span>}
            {doc.formato === "pdf" && doc.bloques === 0 && <span className="insignia">Escaneo</span>}
            <br /><span className="suave chico">{fechaHora(doc.creado_en)}{doc.bloques ? ` · ${doc.bloques} ${doc.bloques === 1 ? "pasaje" : "pasajes"}` : ""}</span>
            {doc.avisos.map((a) => <span key={a} className="suave chico"><br />{a}</span>)}
            {doc.lectura?.error && <span className="chico" style={{ color: "var(--mal)" }}><br />{doc.lectura.error}</span>}
          </span>
        </span>
        <span className="fila" style={{ flexWrap: "nowrap" }}>
          {doc.formato === "whatsapp" && <a className="boton" href={`#/chat/${doc.id}`}>Ver chat</a>}
          {sinLeer && enMarcha(doc.lectura?.estado) && <span className={`insignia ${doc.lectura!.estado}`}>Leyendo…</span>}
          {sinLeer && !enMarcha(doc.lectura?.estado) && <button className="secundario" onClick={() => leer([doc])}>Leer con IA</button>}
          <a className="boton secundario" href={`/api/expedientes/documentos/${doc.id}/archivo`} download>Descargar</a>
        </span>
      </li>
    );
  };

  return (
    <>
      <Encabezado volver={{ href: "#/expedientes", texto: "Casos" }} rotulo="Caso" titulo={x.caratula}
                  descripcion={[x.numero && `Expte. ${x.numero}`, x.fuero, JURISDICCIONES[x.jurisdiccion] ?? x.jurisdiccion,
                                x.estado === "archivado" && "Archivado"].filter(Boolean).join(" · ")}
                  acciones={<button className="secundario" onClick={() => archivar(x.estado === "abierto" ? "archivado" : "abierto")}>
                    <Archive className="size-4" aria-hidden="true" />{x.estado === "abierto" ? "Archivar" : "Reabrir"}
                  </button>} />
      {error && <p className="error" role="alert">{error}</p>}

      <div className="mb-4 grid gap-4 md:grid-cols-2">
        <section className="relative overflow-hidden rounded-2xl border border-border bg-card p-5">
          <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-16 size-48 rounded-full bg-accent-pro/10 blur-3xl" />
          <div className="relative mb-3 flex items-center gap-3">
            <span className="grid size-9 place-items-center rounded-lg border border-border bg-muted text-accent-pro"><Sparkles className="size-4" /></span>
            <h2 className="m-0 font-sans text-[15px] font-semibold">Analizar el caso</h2>
          </div>
          <p className="relative mb-3 mt-0 text-sm leading-relaxed text-muted-foreground">
            Repasa todos los archivos del caso y arma cronología, quién es quién, puntos débiles, prueba y vías posibles.
            Cada punto va citado y controlado. Se abre como un chat, para seguir preguntando.
          </p>
          <form className="apilado relative" onSubmit={analizar}>
            <textarea value={enfoque} onChange={(e) => setEnfoque(e.target.value)} maxLength={4000} aria-label="Qué analizar" style={{ minHeight: "4.5rem" }} />
            <div><button disabled={!tieneTexto || x.estado === "archivado"}>Analizar</button>
              {!tieneTexto && <span className="suave chico"> Primero subí documentos o un chat.</span>}</div>
          </form>
          {analisis.length > 0 && (
            <ul className="lista chico">
              {analisis.map((a) => (
                <li key={a.id}><a href={`#/investigaciones/${a.id}`}>Análisis del {fechaHora(a.creado_en)}</a> <span className={`insignia ${a.estado}`}>{ESTADO[a.estado]}</span></li>
              ))}
            </ul>
          )}
        </section>
        <section className="relative overflow-hidden rounded-2xl border border-border bg-card p-5">
          <div className="mb-3 flex items-center gap-3">
            <span className="grid size-9 place-items-center rounded-lg border border-border bg-muted text-accent-pro"><MessagesSquare className="size-4" /></span>
            <h2 className="m-0 font-sans text-[15px] font-semibold">Chats del caso</h2>
          </div>
          <p className="mb-4 mt-0 text-sm leading-relaxed text-muted-foreground">Consultas sobre este cliente, por escrito, dictando o hablando. El asistente lee los archivos del caso y recuerda lo que ya preguntaste.</p>
          <div><button onClick={conversar} disabled={x.estado === "archivado"}><Plus className="size-4" aria-hidden="true" />Nuevo chat</button></div>
          {convs.length > 0 && (
            <ul className="lista chico">
              {convs.map((c) => <li key={c.id}><a href={`#/conversaciones/${c.id}`}>{c.titulo}</a> <span className="suave">· {fechaHora(c.creada_en)}</span></li>)}
            </ul>
          )}
        </section>
      </div>

      <section className="tarjeta">
        <h2 className="mb-3 mt-0 font-sans text-[15px] font-semibold">Archivos del caso</h2>
        <label onDragOver={(e) => { e.preventDefault(); setArrastrando(true); }} onDragLeave={() => setArrastrando(false)}
               onDrop={(e) => { e.preventDefault(); setArrastrando(false); subir(e.dataTransfer.files); }}
               className={cn("mb-4 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed px-6 py-8 text-center font-normal transition-colors",
                             arrastrando ? "border-accent-pro bg-accent-pro/10" : "border-border hover:border-[#3a3a40] hover:bg-muted/40")}>
          <motion.span animate={{ y: arrastrando ? -4 : 0, scale: arrastrando ? 1.08 : 1 }} transition={{ type: "spring", stiffness: 400, damping: 22 }}
                       className="grid size-11 place-items-center rounded-full border border-border bg-muted text-accent-pro">
            <UploadCloud className="size-5" aria-hidden="true" />
          </motion.span>
          <span className="text-sm font-medium text-foreground">
            {subiendo ? "Subiendo…" : arrastrando ? "Soltá para subir" : "Arrastrá archivos acá o hacé clic para elegirlos"}
          </span>
          <span className="max-w-lg text-xs leading-relaxed text-muted-foreground">
            Chats de WhatsApp (.txt o .zip con archivos), PDF, Word, fotos, capturas y audios, hasta 100 MB. Las fotos y escaneos se leen con IA;
            los audios se transcriben en este servidor. Lo cargado no se edita: así lo citado no cambia.
          </span>
          <input type="file" multiple hidden disabled={subiendo}
                 accept=".txt,.zip,.pdf,.docx,.html,.htm,image/jpeg,image/png,image/webp,image/gif,audio/*,.opus"
                 onChange={(e) => { subir(e.target.files); e.target.value = ""; }} />
        </label>
        {aviso && (
          <div className="ok" role="status">{aviso.texto}
            {aviso.detalles.length > 0 && <ul className="chico" style={{ margin: ".3rem 0 0" }}>{aviso.detalles.map((a) => <li key={a}>{a}</li>)}</ul>}
          </div>
        )}
        {principales.length === 0 ? <p className="vacio">Sin archivos.</p> : (
          <ul className="lista">
            {principales.map((doc) => {
              const derivados = hijos(doc.id);
              const fotos = derivados.filter((h) => h.formato === "imagen");
              const otros = derivados.filter((h) => h.formato !== "imagen");
              const sinLeer = fotos.filter((f) => !leidos.has(f.id) && !enMarcha(f.lectura?.estado));
              return [
                fila(doc),
                ...otros.map((h) => <div key={h.id} className="derivado"><ul className="lista">{fila(h)}{hijos(h.id).map(fila)}</ul></div>),
                fotos.length > 0 && (
                  <li key={`${doc.id}-fotos`} className="derivado">
                    <details>
                      <summary>{fotos.length} foto{fotos.length > 1 ? "s" : ""} del chat</summary>
                      {sinLeer.length > 0 && (
                        <p className="chico"><button className="secundario" onClick={() => leer(sinLeer)}>Leer {sinLeer.length} con IA</button>
                          <span className="suave"> Cada lectura tiene un costo.</span></p>
                      )}
                      <ul className="lista">{fotos.flatMap((f) => [fila(f), ...hijos(f.id).map(fila)])}</ul>
                    </details>
                  </li>
                ),
              ];
            })}
          </ul>
        )}
      </section>

      {d.grabaciones.length > 0 && (
        <section className="tarjeta">
          <h2>Grabaciones y audios</h2>
          <p className="suave chico">Se transcriben en el propio servidor: el audio no se envía a ningún proveedor.</p>
          <ul className="lista">
            {d.grabaciones.map((g) => (
              <li key={g.id} className="fila entre">
                <span>
                  <span className="titulo">{g.nombre}</span><br />
                  <span className="suave chico">{fechaHora(g.creada_en)} · {g.formato.toUpperCase()}</span>
                  {g.trabajo?.error && <span className="chico" style={{ color: "var(--mal)" }}><br />{g.trabajo.error}</span>}
                </span>
                <span className="fila">
                  {g.trabajo && <span className={`insignia ${g.trabajo.estado}`}>{g.trabajo.estado === "completado" ? "Transcripta" : ESTADO[g.trabajo.estado]}</span>}
                  <a className="boton secundario" href={`/api/expedientes/grabaciones/${g.id}/audio`} download>Audio</a>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="dos">
        <section className="tarjeta">
          <h2>Notas</h2>
          <form className="apilado" onSubmit={agregarNota}>
            <textarea required maxLength={5000} value={nota} onChange={(e) => setNota(e.target.value)} placeholder="Una nota interna del caso" style={{ minHeight: "4.5rem" }} />
            <div><button disabled={!nota.trim()}>Agregar nota</button></div>
          </form>
          <ul className="lista" style={{ marginTop: ".6rem" }}>
            {d.notas.map((n) => (
              <li key={n.id}><span style={{ whiteSpace: "pre-wrap" }}>{n.texto}</span><br /><span className="suave chico">{fechaHora(n.creada_en)}</span></li>
            ))}
          </ul>
        </section>
        <section className="tarjeta">
          <h2>Vencimientos y audiencias</h2>
          <p className="suave chico">Los plazos los cargás vos: el sistema todavía no los calcula.</p>
          <NuevoEvento expedienteId={x.id} alCrear={cargar} />
          <ul className="lista" style={{ marginTop: ".6rem" }}>
            {d.agenda.map((v) => (
              <li key={v.id}>
                <label className="linea">
                  <input type="checkbox" checked={v.hecho} onChange={(e) => marcar(v.id, e.target.checked)} />
                  <span style={{ textDecoration: v.hecho ? "line-through" : undefined }}>
                    <strong>{fecha(v.fecha)}</strong> · {v.titulo} <span className="insignia">{TIPOS_AGENDA[v.tipo]}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
