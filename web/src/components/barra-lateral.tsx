/**
 * Barra lateral: nuevo chat y secciones arriba, casos (uno por cliente) con sus chats y chats sin caso.
 * Las líneas de sidebar-001 quedan solo para los chats. Clic derecho en un caso o un chat:
 * renombrar, nombrar con IA, nuevo chat y eliminar (con confirmación).
 */
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  BarChart3, CalendarDays, ChevronRight, LibraryBig, Loader2, LogOut, MessageSquarePlus, Pencil, Plus, Scale,
  Sparkles, SquarePen, Trash2, BriefcaseBusiness,
} from "lucide-react";

import { api, type Conversacion, type Expediente, type Trabajo, type Yo } from "@/api";
import { ir } from "@/ruta";
import { cn } from "@/lib/utils";
import {
  Sidebar001, Sidebar001Content, Sidebar001Footer, Sidebar001Header, Sidebar001Item,
} from "@/components/unlumen-ui/sidebar-001";
import {
  ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuSeparator, ContextMenuTrigger,
} from "@/components/ui/context-menu";

type Tipo = "expediente" | "conversacion";
type Objeto = { tipo: Tipo; id: string; nombre: string };
const espera = (ms: number) => new Promise((r) => setTimeout(r, ms));
const ruta = (tipo: Tipo) => (tipo === "expediente" ? "expedientes" : "conversaciones");

export function BarraLateral({ yo, seccion, id, proyectos, chats, urgentes, refrescar, alSalir }: {
  yo: Yo; seccion: string; id?: string; proyectos: Expediente[]; chats: Conversacion[]; urgentes: number;
  refrescar: () => void; alSalir: () => void;
}) {
  const chatActual = seccion === "conversaciones" ? chats.find((c) => c.id === id) : undefined;
  const proyectoActual = seccion === "expedientes" ? id : chatActual?.expediente_id ?? undefined;
  const [abiertos, setAbiertos] = useState<Set<string>>(() => new Set(proyectoActual ? [proyectoActual] : []));
  const [editando, setEditando] = useState<string | null>(null);
  const [nombrando, setNombrando] = useState<Set<string>>(new Set());
  const [borrando, setBorrando] = useState<Objeto | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (proyectoActual) setAbiertos((s) => (s.has(proyectoActual) ? s : new Set(s).add(proyectoActual)));
  }, [proyectoActual]);
  useEffect(() => {
    if (!error) return;
    const t = setTimeout(() => setError(""), 5000);
    return () => clearTimeout(t);
  }, [error]);

  const alternar = (p: string) => setAbiertos((s) => {
    const n = new Set(s);
    if (n.has(p)) n.delete(p);
    else n.add(p);
    return n;
  });
  const nuevoProyecto = async () => {
    try {
      const e = await api.post<Expediente>("/api/expedientes", {});
      refrescar();
      ir("expedientes", e.id);
    } catch (err) { setError((err as Error).message); }
  };
  const nuevoChat = async (expediente_id: string | null = null) => {
    try {
      const c = await api.post<Conversacion>("/api/conversaciones", { expediente_id });
      if (expediente_id) setAbiertos((s) => new Set(s).add(expediente_id));
      refrescar();
      ir("conversaciones", c.id);
    } catch (err) { setError((err as Error).message); }
  };
  const renombrar = async (o: Objeto, nombre: string) => {
    setEditando(null);
    const limpio = nombre.trim();
    if (!limpio || limpio === o.nombre) return;
    try {
      await api.patch(`/api/${ruta(o.tipo)}/${o.id}`, o.tipo === "expediente" ? { caratula: limpio } : { titulo: limpio });
      refrescar();
    } catch (err) { setError((err as Error).message); }
  };
  const nombrarConIA = async (o: Objeto) => {
    setNombrando((s) => new Set(s).add(o.id));
    try {
      const { trabajo } = await api.post<{ trabajo: string }>(`/api/${ruta(o.tipo)}/${o.id}/nombrar`);
      for (let i = 0; i < 40; i++) {
        await espera(700);
        const t = await api.get<Trabajo>(`/api/trabajos/${trabajo}`);
        if (t.estado === "fallido") { setError(t.error ?? "No se pudo nombrar."); break; }
        if (t.estado === "completado" || t.estado === "cancelado") break;
      }
      refrescar();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setNombrando((s) => { const n = new Set(s); n.delete(o.id); return n; });
    }
  };
  const eliminar = async (o: Objeto) => {
    setBorrando(null);
    try {
      await api.borrar(`/api/${ruta(o.tipo)}/${o.id}`);
      const viendo = (o.tipo === "expediente" && proyectoActual === o.id) || (o.tipo === "conversacion" && chatActual?.id === o.id);
      if (viendo) ir(o.tipo === "expediente" ? "expedientes" : "investigar");
      refrescar();
    } catch (err) { setError((err as Error).message); }
  };

  const menu = (o: Objeto, extra?: React.ReactNode) => (
    // Sin devolver el foco al cerrar: si no, se lo saca al cuadro de renombrar.
    <ContextMenuContent onCloseAutoFocus={(e) => e.preventDefault()}>
      <ContextMenuItem onSelect={() => setEditando(o.id)}><Pencil />Renombrar</ContextMenuItem>
      <ContextMenuItem onSelect={() => nombrarConIA(o)}><Sparkles />Nombrar con IA</ContextMenuItem>
      {extra}
      <ContextMenuSeparator />
      <ContextMenuItem peligro onSelect={() => setBorrando(o)}><Trash2 />Eliminar</ContextMenuItem>
    </ContextMenuContent>
  );

  const chat = (c: Conversacion) => {
    const o: Objeto = { tipo: "conversacion", id: c.id, nombre: c.titulo };
    return (
      <ContextMenu key={c.id}>
        <ContextMenuTrigger asChild>
          <div className="relative">
            {editando === c.id ? (
              <EditarNombre valor={c.titulo} alGuardar={(n) => renombrar(o, n)} alCancelar={() => setEditando(null)} className="ml-6" />
            ) : (
              <Sidebar001Item href={`#/conversaciones/${c.id}`} isActive={chatActual?.id === c.id}
                              label={<span className="inline-flex min-w-0 items-center gap-1.5">
                                <span className="truncate">{c.titulo}</span>
                                {nombrando.has(c.id) && <Loader2 className="size-3 shrink-0 animate-spin text-accent-pro" />}
                              </span>} />
            )}
          </div>
        </ContextMenuTrigger>
        {menu(o)}
      </ContextMenu>
    );
  };

  const sueltos = chats.filter((c) => !c.expediente_id);

  return (
    <>
      <Sidebar001 className="h-full bg-sidebar" defaultWidth={268} minWidth={216} maxWidth={380}>
        <Sidebar001Header>
          <a href="#/investigar" className="flex items-center gap-2.5 rounded-md px-1 py-1 text-foreground no-underline">
            <span className="grid size-8 place-items-center rounded-lg bg-primary text-primary-foreground shadow-sm">
              <Scale className="size-4" aria-hidden="true" />
            </span>
            <span className="leading-tight">
              <span className="block font-serif text-[17px] font-semibold">Asistente legal</span>
              <span className="block text-[11px] uppercase tracking-[0.12em] text-muted-foreground">Estudio · San Juan</span>
            </span>
          </a>
        </Sidebar001Header>

        <nav className="grid gap-0.5 px-3 pb-1 pt-2" aria-label="Secciones">
          <Seccion href="#/investigar" icono={SquarePen} activo={seccion === "investigar" || seccion === "" || seccion === undefined}>Nuevo chat</Seccion>
          <Seccion href="#/agenda" icono={CalendarDays} activo={seccion === "agenda"}
                   extra={urgentes > 0 && <span className="ml-auto rounded-full bg-accent-pro/15 px-1.5 text-[11px] font-semibold text-accent-pro">{urgentes}</span>}>
            Agenda
          </Seccion>
          <Seccion href="#/fuentes" icono={LibraryBig} activo={seccion === "fuentes"}>Fuentes</Seccion>
          {yo.rol === "admin" && <Seccion href="#/consumo" icono={BarChart3} activo={seccion === "consumo"}>Consumo</Seccion>}
        </nav>

        <Sidebar001Content className="px-3 pt-1">
          <Cabecera titulo="Casos" href="#/expedientes" activo={seccion === "expedientes" && !id}
                    accion={<BotonIcono titulo="Nuevo caso" onClick={nuevoProyecto}><Plus /></BotonIcono>} />
          {proyectos.length === 0 && (
            <button type="button" onClick={nuevoProyecto} className="mb-2 w-full rounded-md border border-dashed border-border px-3 py-2 text-left text-xs text-muted-foreground hover:text-foreground">
              Creá un caso por cliente: sus archivos, chats y vencimientos quedan juntos.
            </button>
          )}
          {proyectos.map((p) => {
            const o: Objeto = { tipo: "expediente", id: p.id, nombre: p.caratula };
            const abierto = abiertos.has(p.id);
            const suyos = chats.filter((c) => c.expediente_id === p.id);
            return (
              <div key={p.id} className="mb-0.5">
                <ContextMenu>
                  <ContextMenuTrigger asChild>
                    <div className={cn("group relative z-1 flex items-center gap-0.5 rounded-md text-sm transition-colors",
                                       seccion === "expedientes" && id === p.id ? "bg-accent text-foreground" : "text-foreground/70 hover:bg-accent/50 hover:text-foreground")}>
                      <button type="button" onClick={() => alternar(p.id)} aria-label={abierto ? "Cerrar" : "Abrir"} aria-expanded={abierto}
                              className="grid size-7 shrink-0 place-items-center text-foreground/35 hover:text-foreground">
                        <motion.span animate={{ rotate: abierto ? 90 : 0 }} transition={{ type: "spring", stiffness: 500, damping: 30 }}>
                          <ChevronRight className="size-3.5" />
                        </motion.span>
                      </button>
                      {editando === p.id ? (
                        <EditarNombre valor={p.caratula} alGuardar={(n) => renombrar(o, n)} alCancelar={() => setEditando(null)} />
                      ) : (
                        <a href={`#/expedientes/${p.id}`} className="flex min-w-0 flex-1 items-center gap-2 py-1.5 text-inherit no-underline">
                          <BriefcaseBusiness className="size-3.5 shrink-0 text-accent-pro/80" aria-hidden="true" />
                          <span className="truncate">{p.caratula}</span>
                          {nombrando.has(p.id) && <Loader2 className="size-3 shrink-0 animate-spin text-accent-pro" />}
                        </a>
                      )}
                      <BotonIcono titulo="Nuevo chat en este caso" onClick={() => nuevoChat(p.id)} className="opacity-0 group-hover:opacity-100 focus:opacity-100">
                        <Plus />
                      </BotonIcono>
                    </div>
                  </ContextMenuTrigger>
                  {menu(o, <ContextMenuItem onSelect={() => nuevoChat(p.id)}><MessageSquarePlus />Nuevo chat</ContextMenuItem>)}
                </ContextMenu>
                <AnimatePresence initial={false}>
                  {abierto && (
                    <motion.div initial={{ height: 0 }} animate={{ height: "auto" }} exit={{ height: 0 }}
                                transition={{ type: "spring", stiffness: 420, damping: 34 }} style={{ overflow: "hidden" }}>
                      <div className="flex flex-col pb-1 pl-4">
                        {suyos.map(chat)}
                        {suyos.length === 0 && (
                          <button type="button" onClick={() => nuevoChat(p.id)} className="ml-6 py-1.5 text-left text-xs text-muted-foreground hover:text-foreground">
                            + Nuevo chat
                          </button>
                        )}
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            );
          })}

          <Cabecera titulo="Chats sin caso" accion={<BotonIcono titulo="Nuevo chat" onClick={() => nuevoChat()}><Plus /></BotonIcono>} />
          {sueltos.length === 0 ? (
            <p className="m-0 px-1 text-xs text-muted-foreground">Los chats sin caso aparecen acá.</p>
          ) : sueltos.map(chat)}
        </Sidebar001Content>

        <Sidebar001Footer className="flex items-center gap-2.5">
          <span className="grid size-8 shrink-0 place-items-center rounded-full bg-accent-pro/15 font-serif text-sm font-semibold text-accent-pro">
            {yo.nombre.charAt(0).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1 leading-tight">
            <span className="block truncate text-sm font-medium">{yo.nombre}</span>
            <span className="block text-xs text-muted-foreground">{yo.rol === "admin" ? "Administración" : "Abogada"}</span>
          </span>
          <BotonIcono titulo="Salir" onClick={alSalir} className="size-8"><LogOut /></BotonIcono>
        </Sidebar001Footer>
      </Sidebar001>

      <AnimatePresence>
        {error && (
          <motion.div role="alert" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 8 }}
                      className="fixed bottom-4 left-4 z-[60] max-w-sm rounded-lg border border-red-500/30 bg-[#1a1011] px-4 py-3 text-sm text-red-300 shadow-xl">
            {error}
          </motion.div>
        )}
      </AnimatePresence>
      {/* Se cierra al instante: no espera una animación de salida. */}
      {borrando && <Confirmar objeto={borrando} alCancelar={() => setBorrando(null)} alConfirmar={() => eliminar(borrando)} />}
    </>
  );
}

function Seccion({ href, icono: Icono, activo, children, extra }: {
  href: string; icono: React.ElementType; activo: boolean; children: React.ReactNode; extra?: React.ReactNode;
}) {
  return (
    <a href={href} aria-current={activo ? "page" : undefined}
       className={cn("flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm no-underline transition-colors",
                     activo ? "bg-accent font-medium text-foreground" : "text-foreground/60 hover:bg-accent/50 hover:text-foreground")}>
      <Icono className={cn("size-4 shrink-0", activo ? "text-accent-pro" : "")} aria-hidden="true" />
      {children}
      {extra}
    </a>
  );
}

function Cabecera({ titulo, href, activo, accion }: { titulo: string; href?: string; activo?: boolean; accion?: React.ReactNode }) {
  return (
    <div className="mt-3 flex items-center justify-between px-1 pb-1.5 pt-2">
      {href ? (
        <a href={href} className={cn("text-xs font-medium uppercase tracking-[0.12em] no-underline transition-colors",
                                     activo ? "text-foreground" : "text-foreground/40 hover:text-foreground/70")}>{titulo}</a>
      ) : <span className="text-xs font-medium uppercase tracking-[0.12em] text-foreground/40">{titulo}</span>}
      {accion}
    </div>
  );
}

function BotonIcono({ titulo, onClick, children, className }: {
  titulo: string; onClick: () => void; children: React.ReactNode; className?: string;
}) {
  return (
    <button type="button" title={titulo} aria-label={titulo} onClick={onClick}
            className={cn("grid size-6 shrink-0 place-items-center rounded-md text-foreground/45 transition-colors hover:bg-accent hover:text-foreground [&_svg]:size-3.5", className)}>
      {children}
    </button>
  );
}

function EditarNombre({ valor, alGuardar, alCancelar, className }: {
  valor: string; alGuardar: (n: string) => void; alCancelar: () => void; className?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const listo = useRef(false);
  useEffect(() => {
    const t = setTimeout(() => { ref.current?.focus(); ref.current?.select(); }, 0);
    return () => clearTimeout(t);
  }, []);
  const guardar = () => { if (!listo.current) { listo.current = true; alGuardar(ref.current?.value ?? valor); } };
  return (
    <input ref={ref} defaultValue={valor} maxLength={200} aria-label="Nuevo nombre"
           onKeyDown={(e) => {
             if (e.key === "Enter") guardar();
             if (e.key === "Escape") { listo.current = true; alCancelar(); }
           }}
           onBlur={guardar}
           className={cn("my-0.5 min-w-0 flex-1 rounded-md border border-accent-pro/50 bg-background px-2 py-1 text-sm text-foreground outline-none", className)} />
  );
}

function Confirmar({ objeto, alCancelar, alConfirmar }: { objeto: Objeto; alCancelar: () => void; alConfirmar: () => void }) {
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => e.key === "Escape" && alCancelar();
    addEventListener("keydown", tecla);
    return () => removeEventListener("keydown", tecla);
  }, [alCancelar]);
  const proyecto = objeto.tipo === "expediente";
  return (
    <motion.div className="fixed inset-0 z-[70] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
                initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={alCancelar}>
      <motion.div role="alertdialog" aria-modal="true" aria-labelledby="titulo-borrar" onClick={(e) => e.stopPropagation()}
                  initial={{ scale: 0.96, y: 8 }} animate={{ scale: 1, y: 0 }} exit={{ scale: 0.96, y: 8 }}
                  className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-2xl">
        <span className="mb-4 grid size-10 place-items-center rounded-full bg-red-500/10 text-red-400"><Trash2 className="size-5" /></span>
        <h2 id="titulo-borrar" className="m-0 font-sans text-lg font-semibold">¿Eliminar «{objeto.nombre}»?</h2>
        <p className="mb-0 mt-2 text-sm leading-relaxed text-muted-foreground">
          {proyecto
            ? "Se borra el caso con sus archivos, chats, notas, vencimientos e investigaciones. No se puede deshacer."
            : "Se borran sus preguntas y respuestas. No se puede deshacer."}
        </p>
        <div className="mt-6 flex justify-end gap-2">
          <button type="button" onClick={alCancelar} autoFocus
                  className="rounded-lg border border-border px-4 py-2 text-sm font-medium text-foreground hover:bg-accent">Cancelar</button>
          <button type="button" onClick={alConfirmar}
                  className="rounded-lg bg-red-500/90 px-4 py-2 text-sm font-semibold text-white hover:bg-red-500">Eliminar</button>
        </div>
      </motion.div>
    </motion.div>
  );
}
