/**
 * Cuadro para escribirle al asistente, el mismo en el inicio y en cada chat:
 * + (subir archivos al caso, analizar el caso), selector flotante de caso, modo de investigación,
 * dictado en vivo, conversación por voz y enviar.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowUp, AudioLines, BriefcaseBusiness, ChevronDown, CloudUpload, FolderOpen, Mic, Plus, ScanSearch, Search, Sparkles,
  Square, Telescope, X,
} from "lucide-react";

import { api, type Expediente, type ResumenSubida } from "../api";
import { useApp } from "../App";
import { useDictado, useRevelado } from "../dictado";
import { ir } from "../ruta";
import { Flotante, Opcion } from "./Flotante";
import { cn } from "@/lib/utils";

export type Modo = "automatico" | "investigar" | "investigar_profundo";

export const MODOS: { valor: Modo; nombre: string; texto: string; icono: React.ElementType }[] = [
  { valor: "automatico", nombre: "Automático", icono: Sparkles,
    texto: "Decide solo: charla, investiga o va a fondo según lo que preguntes." },
  { valor: "investigar", nombre: "Normal", icono: Search,
    texto: "Investiga lo esencial y verifica cada cita contra el texto." },
  { valor: "investigar_profundo", nombre: "Profunda", icono: Telescope,
    texto: "Más lecturas, excepciones y posturas contrarias. Tarda y cuesta más." },
];

const CLAVE_MODO = "modo-investigacion";
export function useModo(): [Modo, (m: Modo) => void] {
  const [modo, setModo] = useState<Modo>(() => {
    try {
      const v = localStorage.getItem(CLAVE_MODO);
      return MODOS.some((m) => m.valor === v) ? v as Modo : "automatico";
    } catch { return "automatico"; }
  });
  return [modo, (m) => {
    setModo(m);
    try { localStorage.setItem(CLAVE_MODO, m); } catch { /* sin almacenamiento: dura lo que la pestaña */ }
  }];
}

export const ENFOQUE = "Analizá el caso completo: qué pasó y cuándo, quién dijo qué, puntos débiles, prueba con la que se cuenta y cómo se puede reclamar o apelar.";
const ACEPTA = ".txt,.zip,.pdf,.docx,.html,.htm,image/jpeg,image/png,image/webp,image/gif,audio/*,.opus";

export function resumenSubida(r: ResumenSubida): string {
  const n = (k: string) => r.documentos.filter((d) => d.tipo === k && d.nuevo).length;
  const partes = [
    n("chat") && `${n("chat")} chat${n("chat") > 1 ? "s" : ""} de WhatsApp`,
    n("texto") && `${n("texto")} documento${n("texto") > 1 ? "s" : ""}`,
    n("imagen") && `${n("imagen")} foto${n("imagen") > 1 ? "s" : ""}`,
    n("escaneo") && `${n("escaneo")} escaneo${n("escaneo") > 1 ? "s" : ""}`,
    r.grabaciones.length && `${r.grabaciones.length} audio${r.grabaciones.length > 1 ? "s" : ""} para transcribir`,
  ].filter(Boolean);
  const repetidos = r.documentos.filter((d) => !d.nuevo).length;
  return (partes.length ? `Se cargó: ${partes.join(", ")}.` : "No se cargó nada nuevo.")
    + (repetidos ? ` ${repetidos} ya estaba${repetidos > 1 ? "n" : ""} cargado${repetidos > 1 ? "s" : ""}.` : "")
    + (r.para_leer.length ? " Las fotos y escaneos sueltos se están leyendo con IA." : "");
}

type Pendiente = { tipo: "subir"; archivos: File[] } | { tipo: "analizar" } | null;
type Subida = { estado: "subiendo"; texto: string } | { estado: "listo"; texto: string; avisos: string[] } | { estado: "error"; texto: string };

export function Compositor({
  texto, setTexto, caso, alElegirCaso, modo, setModo, alEnviar, alAnalizar, alConversar, alSubido,
  ocupado = false, enviando = false, lado = "arriba", placeholder = "Escribile al asistente…", derecha, grande = false,
  autoFocus = false, error,
}: {
  texto: string; setTexto: (t: string) => void;
  caso: string | null; alElegirCaso: (id: string | null) => Promise<void> | void;
  modo: Modo; setModo: (m: Modo) => void;
  alEnviar: () => void;
  alAnalizar: (caso: string) => void;
  alConversar?: () => void;
  alSubido?: () => void;
  ocupado?: boolean; enviando?: boolean;
  lado?: "arriba" | "abajo";
  placeholder?: string;
  derecha?: ReactNode;
  grande?: boolean;
  autoFocus?: boolean;
  error?: string;
}) {
  const { casos, chats, refrescarCasos } = useApp();
  const [pendiente, setPendiente] = useState<Pendiente>(null);
  const [selector, setSelector] = useState(false);
  const [subida, setSubida] = useState<Subida | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const archivo = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const textoActual = useRef(texto);
  textoActual.current = texto;

  const dictado = useDictado((t) => setTexto([textoActual.current.trim(), t].filter(Boolean).join(" ")));
  const enVivo = useRevelado(dictado.interino);
  const dictando = dictado.estado === "dictando" || dictado.estado === "cerrando";
  const visible = dictando ? [texto.trim(), enVivo].filter(Boolean).join(" ") : texto;
  useEffect(() => { if (dictando && area.current) area.current.scrollTop = area.current.scrollHeight; }, [visible, dictando]);

  // Primero los casos con chats recientes, después el resto.
  const ordenados = useMemo(() => {
    const uso = new Map<string, number>();
    chats.forEach((c, i) => { if (c.expediente_id && !uso.has(c.expediente_id)) uso.set(c.expediente_id, i); });
    return [...casos].sort((a, b) => (uso.get(a.id) ?? 1e6) - (uso.get(b.id) ?? 1e6));
  }, [casos, chats]);
  const actual = casos.find((c) => c.id === caso);

  const subir = async (archivos: File[], destino: string) => {
    if (!archivos.length) return;
    setSubida({ estado: "subiendo", texto: archivos.length === 1 ? `Subiendo ${archivos[0].name}…` : `Subiendo ${archivos.length} archivos…` });
    const datos = new FormData();
    for (const f of archivos) datos.append("archivos", f, f.name);
    try {
      const r = await api.post<ResumenSubida>(`/api/expedientes/${destino}/archivos`, datos);
      setSubida({ estado: "listo", texto: resumenSubida(r), avisos: r.avisos });
      refrescarCasos();
      alSubido?.();
    } catch (e) {
      setSubida({ estado: "error", texto: (e as Error).message });
    }
  };
  const recibir = (lista: FileList | null) => {
    const archivos = Array.from(lista ?? []);
    if (!archivos.length) return;
    if (caso) return void subir(archivos, caso);
    setPendiente({ tipo: "subir", archivos });
    setSelector(true);
  };
  const analizar = () => {
    if (caso) return alAnalizar(caso);
    setPendiente({ tipo: "analizar" });
    setSelector(true);
  };
  const elegir = async (id: string | null) => {
    setSelector(false);
    const p = pendiente;
    setPendiente(null);
    await alElegirCaso(id);
    if (!id || !p) return;
    if (p.tipo === "subir") void subir(p.archivos, id);
    else alAnalizar(id);
  };

  const puedeEnviar = !!texto.trim() && !ocupado && !dictando;
  const enviar = () => { if (puedeEnviar) alEnviar(); };

  return (
    <div className="relative">
      <AnimatePresence>
        {subida && (
          <motion.div initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 4 }}
                      className={cn("mb-2 flex items-start gap-2.5 rounded-xl border px-3 py-2 text-sm",
                                    subida.estado === "error" ? "border-red-500/30 bg-red-500/10 text-red-200" : "border-border bg-card text-foreground")}>
            <CloudUpload className={cn("mt-0.5 size-4 shrink-0", subida.estado === "subiendo" ? "animate-pulse text-accent-pro" : "text-muted-foreground")} aria-hidden="true" />
            <span className="min-w-0 flex-1" role="status">
              {subida.texto}
              {subida.estado === "listo" && actual && <> Quedó en <a href={`#/expedientes/${actual.id}`}>{actual.caratula}</a>.</>}
              {subida.estado === "listo" && subida.avisos.map((a) => <span key={a} className="mt-0.5 block text-xs text-muted-foreground">{a}</span>)}
            </span>
            {subida.estado !== "subiendo" && (
              <button type="button" data-slot="cerrar" onClick={() => setSubida(null)} aria-label="Cerrar aviso"
                      className="grid size-6 shrink-0 place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
                <X className="size-3.5" />
              </button>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      <div onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setArrastrando(true); } }}
           onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setArrastrando(false); }}
           onDrop={(e) => { e.preventDefault(); setArrastrando(false); recibir(e.dataTransfer.files); }}
           className={cn("compositor relative rounded-[1.35rem] border bg-[#1b1b1e] transition-colors",
                         "shadow-[0_1px_0_rgb(255_255_255/4%)_inset,0_24px_60px_-34px_rgb(0_0_0/95%)]",
                         arrastrando ? "border-accent-pro/70" : "border-[#303034] focus-within:border-[#4a4a50]")}>
        {arrastrando && (
          <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center rounded-[1.35rem] bg-[#1b1b1e]/90 text-sm text-accent-pro">
            Soltá los archivos para subirlos {actual ? `a ${actual.caratula}` : "a un caso"}
          </div>
        )}
        <textarea ref={area} value={visible} readOnly={dictando} autoFocus={autoFocus} maxLength={4000} rows={1}
                  onChange={(e) => setTexto(e.target.value)} aria-label="Mensaje"
                  placeholder={dictado.estado === "abriendo" ? "Abriendo el micrófono…" : dictando ? "Te escucho…" : placeholder}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); enviar(); }
                  }}
                  className={cn("block w-full resize-none border-0 bg-transparent px-4 pt-3.5 text-[16px] leading-relaxed text-foreground",
                                "placeholder:text-muted-foreground/60 focus:shadow-none [field-sizing:content]",
                                grande ? "min-h-[5.5rem] max-h-[16rem]" : "min-h-[2.9rem] max-h-[12rem]",
                                dictando && "caret-transparent")} />
        <div className="flex items-center gap-1 px-2 pb-2 pt-1">
          <Flotante lado={lado} boton={({ abierto, alternar }) => (
            <Boton titulo="Adjuntar o analizar" onClick={alternar} activo={abierto}><Plus /></Boton>
          )}>
            {(cerrar) => (
              <>
                <Opcion icono={CloudUpload} titulo="Subir archivos al caso"
                        texto="Chats de WhatsApp (.txt o .zip), PDF, Word, fotos y audios."
                        onClick={() => { cerrar(); archivo.current?.click(); }} />
                <Opcion icono={ScanSearch} titulo="Analizar el caso completo"
                        texto="Cronología, quién dijo qué, puntos débiles y vías posibles."
                        onClick={() => { cerrar(); analizar(); }} disabled={ocupado} />
                {actual && (
                  <Opcion icono={FolderOpen} titulo="Abrir la ficha del caso" texto="Archivos, notas y vencimientos."
                          onClick={() => { cerrar(); ir("expedientes", actual.id); }} />
                )}
              </>
            )}
          </Flotante>
          <input ref={archivo} type="file" multiple hidden accept={ACEPTA}
                 onChange={(e) => { recibir(e.target.files); e.target.value = ""; }} />

          <Flotante lado={lado} abierto={selector} alCambiar={(v) => { setSelector(v); if (!v) setPendiente(null); }}
                    className="w-80"
                    boton={({ abierto, alternar }) => (
                      <button type="button" data-slot="caso" onClick={alternar} aria-expanded={abierto}
                              title={actual ? `Caso: ${actual.caratula}` : "Elegir un caso"}
                              className={cn("inline-flex h-8 max-w-[13rem] items-center gap-1.5 rounded-full border px-2.5 text-[13px] transition-colors",
                                            actual ? "border-accent-pro/35 bg-accent-pro/10 text-accent-pro hover:bg-accent-pro/15"
                                              : "border-transparent text-muted-foreground hover:bg-accent hover:text-foreground",
                                            abierto && "bg-accent")}>
                        <BriefcaseBusiness className="size-3.5 shrink-0" aria-hidden="true" />
                        <span className="truncate">{actual ? actual.caratula : "Sin caso"}</span>
                        <ChevronDown className="size-3 shrink-0 opacity-70" aria-hidden="true" />
                      </button>
                    )}>
            {() => <SelectorCaso casos={ordenados} caso={caso} pendiente={pendiente} alElegir={elegir} />}
          </Flotante>

          <Flotante lado={lado} className="w-80" boton={({ abierto, alternar }) => {
            const m = MODOS.find((x) => x.valor === modo)!;
            return (
              <button type="button" data-slot="modo" onClick={alternar} aria-expanded={abierto} title="Modo de investigación"
                      className={cn("inline-flex h-8 items-center gap-1.5 rounded-full px-2.5 text-[13px] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground",
                                    abierto && "bg-accent text-foreground")}>
                <m.icono className="size-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">{m.nombre}</span>
                <ChevronDown className="size-3 opacity-70" aria-hidden="true" />
              </button>
            );
          }}>
            {(cerrar) => (
              <>
                <p className="m-0 px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-[0.12em] text-muted-foreground">Cuando hace falta investigar</p>
                {MODOS.map((m) => (
                  <Opcion key={m.valor} icono={m.icono} titulo={m.nombre} texto={m.texto} elegida={modo === m.valor}
                          onClick={() => { setModo(m.valor); cerrar(); }} />
                ))}
              </>
            )}
          </Flotante>

          <div className="ml-auto flex items-center gap-1">
            {derecha ?? (
              <>
                <Boton titulo={dictando ? "Terminar el dictado" : "Dictar"} onClick={() => (dictando ? dictado.parar() : dictado.empezar())}
                       disabled={dictado.estado === "abriendo" || dictado.estado === "cerrando" || enviando}
                       className={dictando ? "dictando bg-red-500/90 text-white hover:bg-red-500" : undefined}>
                  {dictando ? <Square className="size-3.5! fill-current" /> : <Mic />}
                </Boton>
                {alConversar && !texto.trim() && !dictando && (
                  <Boton titulo="Conversar por voz" onClick={alConversar} disabled={ocupado}
                         className="bg-[#2864c9] text-white hover:bg-[#3477e9]"><AudioLines /></Boton>
                )}
              </>
            )}
            {(texto.trim() || dictando) && (
              <Boton titulo="Enviar" onClick={enviar} disabled={!puedeEnviar}
                     className="bg-foreground text-background hover:bg-white disabled:bg-foreground/30">
                <ArrowUp />
              </Boton>
            )}
          </div>
        </div>
      </div>
      {(dictado.error || error) && <p className="error mt-2" role="alert">{dictado.error || error}</p>}
    </div>
  );
}

function Boton({ titulo, onClick, children, disabled, activo, className }: {
  titulo: string; onClick: () => void; children: ReactNode; disabled?: boolean; activo?: boolean; className?: string;
}) {
  return (
    <button type="button" data-slot="boton" title={titulo} aria-label={titulo} onClick={onClick} disabled={disabled}
            className={cn("grid size-9 shrink-0 place-items-center rounded-full text-foreground/75 transition-colors",
                          "hover:bg-accent hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40 [&_svg]:size-[1.15rem]",
                          activo && "bg-accent text-foreground", className)}>
      {children}
    </button>
  );
}

/** Selector flotante: casos recientes, buscar y crear uno nuevo con el nombre del cliente. */
function SelectorCaso({ casos, caso, pendiente, alElegir }: {
  casos: Expediente[]; caso: string | null; pendiente: Pendiente; alElegir: (id: string | null) => void;
}) {
  const { refrescarCasos } = useApp();
  const [busca, setBusca] = useState("");
  const [creando, setCreando] = useState(false);
  const [error, setError] = useState("");
  const limpio = busca.trim();
  const norm = (s: string) => s.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
  const filtrados = limpio ? casos.filter((c) => norm(c.caratula).includes(norm(limpio))) : casos.slice(0, 6);
  const exacto = casos.some((c) => norm(c.caratula) === norm(limpio));
  const crear = async () => {
    if (limpio.length < 3) return setError("Escribí el nombre del cliente (al menos 3 letras).");
    setCreando(true);
    try {
      const e = await api.post<Expediente>("/api/expedientes", { caratula: limpio });
      refrescarCasos();
      alElegir(e.id);
    } catch (err) {
      setError((err as Error).message);
    } finally { setCreando(false); }
  };
  return (
    <div>
      {pendiente && (
        <p className="m-0 px-2.5 pb-1.5 pt-1 text-sm font-medium">
          {pendiente.tipo === "analizar" ? "¿Qué caso analizo?"
            : `¿A qué caso subo ${pendiente.archivos.length === 1 ? "el archivo" : `los ${pendiente.archivos.length} archivos`}?`}
        </p>
      )}
      <div className="flex items-center gap-2 rounded-lg border border-border bg-background px-2.5">
        <Search className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
        <input autoFocus value={busca} onChange={(e) => { setBusca(e.target.value); setError(""); }}
               onKeyDown={(e) => {
                 if (e.key !== "Enter") return;
                 e.preventDefault();
                 if (filtrados.length && limpio) alElegir(filtrados[0].id);
                 else if (limpio) void crear();
               }}
               placeholder="Buscar o escribir el nombre del cliente" aria-label="Buscar o crear un caso"
               className="h-9 border-0 bg-transparent p-0 text-sm focus:shadow-none" />
      </div>
      <p className="m-0 px-2.5 pb-1 pt-2.5 text-[11px] font-medium uppercase tracking-[0.12em] text-muted-foreground">
        {limpio ? "Coincidencias" : "Casos recientes"}
      </p>
      <div className="max-h-64 overflow-y-auto">
        {!pendiente && !limpio && (
          <Opcion icono={X} titulo="Sin caso" texto="Charla o consulta general, sin archivos de un cliente." elegida={caso === null}
                  onClick={() => alElegir(null)} />
        )}
        {filtrados.map((c) => (
          <Opcion key={c.id} icono={BriefcaseBusiness} titulo={c.caratula} elegida={c.id === caso}
                  texto={[c.numero && `Expte. ${c.numero}`, c.fuero].filter(Boolean).join(" · ") || undefined}
                  onClick={() => alElegir(c.id)} />
        ))}
        {limpio && !filtrados.length && <p className="m-0 px-2.5 py-1.5 text-sm text-muted-foreground">No hay un caso con ese nombre.</p>}
      </div>
      <div className="mt-1 border-t border-border pt-1">
        {limpio && !exacto ? (
          <Opcion icono={Plus} titulo={`Caso nuevo: ${limpio}`} texto="Se crea con este nombre. Después podés cambiarlo."
                  onClick={() => void crear()} disabled={creando} />
        ) : (
          <p className="m-0 px-2.5 py-1.5 text-xs text-muted-foreground">Para un caso nuevo, escribí arriba el nombre del cliente.</p>
        )}
        <a href="#/expedientes" className="block rounded-lg px-2.5 py-1.5 text-xs text-muted-foreground no-underline hover:bg-accent hover:text-foreground">
          Ver todos los casos
        </a>
      </div>
      {error && <p className="error mt-1.5">{error}</p>}
    </div>
  );
}
