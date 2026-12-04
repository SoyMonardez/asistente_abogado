import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, BriefcaseBusiness, Mic, MicOff, X } from "lucide-react";

import { api, nuevaClave, type Conversacion as TConv, type Evento, type Trabajo, type TurnoConv } from "../api";
import { useApp } from "../App";
import { Compositor, ENFOQUE, useModo } from "../componentes/Compositor";
import Respuesta, { Escuchar } from "../componentes/Respuesta";
import { useRevelado } from "../dictado";
import { SesionVoz, tomarVozAlEntrar, type Fase } from "../voz";
import { cn } from "@/lib/utils";
import "./conversacion.css";

type Detalle = { conversacion: TConv; turnos: TurnoConv[] };

const BUSQUEDAS: Record<string, string> = {
  principal: "Buscando en la biblioteca de normas", normas: "Buscando la norma en InfoLEG",
  excepciones: "Revisando excepciones", derogaciones: "Revisando si hay derogaciones",
  transitorias: "Revisando normas transitorias", competencia: "Revisando la competencia",
  posicion_contraria: "Buscando la postura contraria", expediente: "Buscando en el expediente",
};

/** Lo que está haciendo el asistente ahora, en una línea y en presente, como en un chat. */
function paso(e: Evento | undefined): string {
  if (!e) return "Pensando…";
  const d = e.datos as Record<string, string | number | undefined>;
  switch (e.tipo) {
    case "pensando": return Number(d.vuelta) > 0 ? "Pensando el siguiente paso…" : "Pensando…";
    case "buscando": return `${BUSQUEDAS[String(d.motivo)] ?? "Buscando"}…`;
    case "trayendo": return `Trayendo ${d.norma ?? "el texto oficial"} de argentina.gob.ar…`;
    case "leyendo": return `Leyendo ${d.titulo}${d.articulo ? `, art. ${d.articulo}` : ""}…`;
    case "resumiendo": return "Repasando el expediente…";
    case "leyendo_archivo": return `Leyendo ${d.nombre}…`;
    case "corrigiendo": return "Revisando y corrigiendo sus propias citas…";
    case "validando": case "verificando": return "Verificando cada cita contra el texto…";
    case "presentando": return "Escribiendo la respuesta…";
    default: return "Pensando…";
  }
}

function Progreso({ id }: { id: string }) {
  const [ultimo, setUltimo] = useState<Evento>();
  useEffect(() => {
    let vivo = true, desde = 0;
    let espera: ReturnType<typeof setTimeout>;
    const mirar = async () => {
      try {
        const t = await api.get<Trabajo>(`/api/trabajos/${id}?desde=${desde}`);
        if (!vivo) return;
        const visibles = t.eventos.filter(e => e.tipo !== "encolado");
        if (t.eventos.length) desde = t.eventos[t.eventos.length - 1].id;
        if (visibles.length) setUltimo(visibles[visibles.length - 1]);
        if (t.estado === "pendiente" || t.estado === "en_curso") espera = setTimeout(mirar, 1000);
      } catch { if (vivo) espera = setTimeout(mirar, 3000); }
    };
    void mirar();
    return () => { vivo = false; clearTimeout(espera); };
  }, [id]);
  const investigando = !!ultimo && ultimo.tipo !== "pensando";
  return (
    <p className="suave paso-vivo" aria-live="polite">
      <span className="girando" /> <span key={ultimo?.id}>{paso(ultimo)}</span>
      {investigando && <a href={`#/investigaciones/${id}`}>Ver pasos</a>}
    </p>
  );
}

export default function Conversacion({ id }: { id: string }) {
  const { yo, version, refrescarCasos, casos } = useApp();
  const [d, setD] = useState<Detalle | null>(null);
  const [texto, setTexto] = useState("");
  const [clave, setClave] = useState(nuevaClave);
  const [modo, setModo] = useModo();
  const sesion = useRef<SesionVoz | null>(null);
  const [fase, setFase] = useState<Fase | null>(null);
  const [pendiente, setPendiente] = useState("");
  const [interino, setInterino] = useState("");
  const enVivo = useRevelado(interino);
  const [muda, setMuda] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState("");
  const final = useRef<HTMLDivElement>(null);

  const cerrar = useCallback(() => {
    const resto = sesion.current?.cerrar();
    if (resto) setTexto(prev => [prev, resto].filter(Boolean).join(" "));
    setPendiente("");
    setInterino("");
    sesion.current = null;
    setFase(null);
    setMuda(false);
  }, []);
  useEffect(() => {
    const ocultar = () => { if (document.hidden) cerrar(); };
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") cerrar(); };
    document.addEventListener("visibilitychange", ocultar);
    window.addEventListener("keydown", tecla);
    window.addEventListener("pagehide", cerrar);
    return () => {
      document.removeEventListener("visibilitychange", ocultar);
      window.removeEventListener("keydown", tecla);
      window.removeEventListener("pagehide", cerrar);
      cerrar();
    };
  }, [cerrar]);
  const ultimaCarga = useRef(0);
  const aplicada = useRef(0);
  const cargar = useCallback(async () => {
    const n = ++ultimaCarga.current;
    try {
      const detalle = await api.get<Detalle>(`/api/conversaciones/${id}`);
      if (n > aplicada.current) { aplicada.current = n; setD(detalle); }
    } catch (e) {
      if (n === ultimaCarga.current) { cerrar(); setError((e as Error).message); }
    }
  }, [id, cerrar]);
  useEffect(() => { cargar(); }, [cargar, version]);
  const enCurso = d?.turnos.some((t) => t.estado === "pendiente" || t.estado === "en_curso");
  useEffect(() => {
    if (!enCurso || sesion.current) return;
    const t = setInterval(cargar, 1500);
    return () => clearInterval(t);
  }, [enCurso, cargar, !!fase]);
  // Cuando cambia el título (por ejemplo, lo puso la IA), la barra lateral se entera enseguida.
  const titulo = d?.conversacion.titulo;
  useEffect(() => { if (titulo) refrescarCasos(); }, [titulo, refrescarCasos]);
  // La IA le pone nombre después de la primera pregunta: mientras tanto se vuelve a mirar.
  const sinNombre = d?.conversacion.titulo === "Chat nuevo" && d.turnos.length > 0;
  useEffect(() => {
    if (!sinNombre || enCurso) return;
    let n = 0;
    const t = setInterval(() => { if (++n > 15) clearInterval(t); cargar(); }, 3000);
    return () => clearInterval(t);
  }, [sinNombre, enCurso, cargar]);
  useEffect(() => { final.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [d?.turnos.length, enCurso, !!fase]);

  const ocupado = enviando || !!enCurso || (fase !== null && fase !== "Te escucho" && fase !== "Leyendo en voz alta");
  const enviar = async (pregunta: string, hablada = false, modoPregunta: string = modo) => {
    if (!pregunta.trim() || (!hablada && ocupado)) return;
    const v = sesion.current;
    v?.pensar();
    setEnviando(true);
    setError("");
    try {
      const r = await api.post<{ trabajo_id: string; estado: string }>(`/api/conversaciones/${id}/preguntas`,
        { texto: pregunta, clave: hablada ? nuevaClave() : clave, voz: hablada, modo: modoPregunta });
      if (!hablada) { setClave(nuevaClave()); if (modoPregunta !== "analizar") setTexto(""); }
      if (v && sesion.current === v) void v.seguir(r.trabajo_id, r.estado === "completado");
      if (!v || r.estado !== "completado" || sesion.current !== v) await cargar();
    } catch (e) {
      cerrar();
      if (hablada) setTexto(prev => [prev, pregunta].filter(Boolean).join(" "));
      setError((e as Error).message);
    } finally { setEnviando(false); }
  };

  // Pasar el chat a otro caso (o sacarlo): desde ahí también busca en los archivos de ese caso.
  const elegirCaso = async (expediente_id: string | null) => {
    if (expediente_id === (d?.conversacion.expediente_id ?? null)) return;
    setError("");
    try {
      await api.patch(`/api/conversaciones/${id}`, { expediente_id });
      await cargar();
      refrescarCasos();
    } catch (e) { setError((e as Error).message); }
  };

  const iniciar = async () => {
    setError("");
    setFase("Conectando…");
    try {
      const v = sesion.current = new SesionVoz();
      v.cambiar = setFase;
      v.actualizar = cargar;
      v.borrador = (texto, enVivo) => { setPendiente(texto); setInterino(enVivo); };
      v.preguntar = texto => void enviar(texto, true);
      v.fallo = (mensaje, borrador) => {
        if (sesion.current !== v) return;
        cerrar();
        if (borrador) setTexto(prev => [prev, borrador].filter(Boolean).join(" "));
        setError(mensaje);
      };
      await v.iniciar().catch(() => v.fallo("Revisá el permiso de micrófono y usá HTTPS o localhost."));
    } catch {
      cerrar();
      setError("Este navegador no admite la conversación por voz.");
    }
  };
  // Si se pidió conversar por voz desde el inicio, arranca sola apenas se abre el chat.
  useEffect(() => { if (tomarVozAlEntrar(id)) void iniciar(); }, [id]);

  if (!d) return error ? <p className="error">{error}</p> : <p className="suave">Cargando…</p>;
  const c = d.conversacion;
  const caso = casos.find((x) => x.id === c.expediente_id);

  return (
    <div className="mx-auto max-w-3xl">
      <header className="mb-6">
        <a href={caso ? `#/expedientes/${caso.id}` : "#/investigar"}
           className="mb-3 inline-flex items-center gap-1.5 text-sm text-muted-foreground no-underline transition-colors hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden="true" />{caso ? "Ficha del caso" : "Inicio"}
        </a>
        <h1 className="m-0 font-serif text-[1.7rem] font-semibold leading-tight tracking-tight text-foreground">{c.titulo}</h1>
        <p className="mb-0 mt-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          {caso ? (
            <a href={`#/expedientes/${caso.id}`}
               className="inline-flex items-center gap-1.5 rounded-full border border-accent-pro/35 bg-accent-pro/10 px-2.5 py-0.5 text-[13px] text-accent-pro no-underline">
              <BriefcaseBusiness className="size-3.5" aria-hidden="true" />{caso.caratula}
            </a>
          ) : <span>Chat sin caso</span>}
          <span aria-hidden="true">·</span>
          <span>Si consultás sobre derecho o el caso, investiga y verifica las fuentes.{yo.voz === "simulado" ? " La voz está en modo de prueba." : ""}</span>
        </p>
      </header>

      <div className="conversacion">
        {d.turnos.length === 0 && <p className="vacio">Escribí, dictá o hablá: un saludo, una duda o una pregunta del caso.</p>}
        {d.turnos.map((t) => (
          <div key={t.trabajo_id}>
            <div className="globo-pregunta">{t.pregunta === ENFOQUE ? "Analizá el caso completo." : t.pregunta}</div>
            <div className="tarjeta globo-respuesta">
              {(t.estado === "pendiente" || t.estado === "en_curso") && <Progreso id={t.trabajo_id} />}
              {t.estado === "fallido" && <p className="error">{t.error}</p>}
              {t.estado === "cancelado" && <p className="suave">Cancelada.</p>}
              {t.resultado && (
                <>
                  <Respuesta r={t.resultado} />
                  <div className="fila entre" style={{ marginTop: ".5rem" }}>
                    {t.resultado.modo !== "charla" && <a className="chico" href={`#/investigaciones/${t.trabajo_id}`}>Ver el control de cada afirmación</a>}
                    {!fase && <Escuchar trabajoId={t.trabajo_id} />}
                  </div>
                </>
              )}
            </div>
          </div>
        ))}
      </div>

      <div ref={final} className="barra-voz">
        {fase && <div className="estado-voz">
          <div aria-hidden="true" className="orbe" data-fase={muda && fase === "Te escucho" ? "silencio" : fase} />
          <span role="status">{muda && fase === "Te escucho" ? "Micrófono silenciado" : fase}</span>
          {(pendiente || enVivo) && <p className="transcripcion-viva" aria-live="polite">
            {pendiente}{pendiente && enVivo ? " " : ""}<span className="interino">{enVivo}</span>
          </p>}
          {!muda && ["Pensando…", "Buscando fuentes…", "Analizando…"].includes(fase) &&
            <small>Podés seguir hablando. Voy a guardar tu aclaración.</small>}
          {fase === "Leyendo en voz alta" &&
            <button type="button" className="secundario chico" onClick={() => sesion.current?.interrumpir()}>Interrumpir</button>}
          {fase === "Te escucho" && !muda && <small>Hablá y hacé una pausa para enviar.</small>}
        </div>}
        <Compositor texto={texto} setTexto={setTexto} caso={c.expediente_id} alElegirCaso={elegirCaso}
                    modo={modo} setModo={setModo} alEnviar={() => void enviar(texto)}
                    alAnalizar={(casoId) => { void (async () => {
                      if (casoId !== c.expediente_id) await elegirCaso(casoId);
                      await enviar(ENFOQUE, false, "analizar");
                    })(); }}
                    alConversar={iniciar} alSubido={cargar} ocupado={ocupado} enviando={enviando} error={error}
                    derecha={fase ? (
                      <>
                        <button type="button" data-slot="boton" aria-pressed={muda} onClick={() => { sesion.current?.silenciar(!muda); setMuda(!muda); }}
                                title={muda ? "Activar micrófono" : "Silenciar micrófono"} aria-label={muda ? "Activar micrófono" : "Silenciar micrófono"}
                                className={cn("grid size-9 place-items-center rounded-full text-foreground/80 transition-colors hover:bg-accent [&_svg]:size-[1.15rem]",
                                              muda && "bg-red-500/80 text-white hover:bg-red-500")}>
                          {muda ? <MicOff /> : <Mic />}
                        </button>
                        <button type="button" data-slot="boton" onClick={cerrar} title="Terminar conversación por voz" aria-label="Terminar conversación por voz"
                                className="grid size-9 place-items-center rounded-full bg-[#2864c9] text-white transition-colors hover:bg-[#3477e9] [&_svg]:size-[1.15rem]">
                          <X />
                        </button>
                      </>
                    ) : undefined} />
      </div>
    </div>
  );
}
