import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";

import { api, cuandoSeVenzaLaSesion, type Conversacion as TConversacion, type EventoAgenda, type Expediente as TExpediente, type Yo } from "./api";
import { useRuta } from "./ruta";
import PanelFuente from "./componentes/PanelFuente";
import Entrar from "./vistas/Entrar";
import Investigar from "./vistas/Investigar";
import Investigacion from "./vistas/Investigacion";
import Expedientes from "./vistas/Expedientes";
import Expediente from "./vistas/Expediente";
import Agenda from "./vistas/Agenda";
import Fuentes from "./vistas/Fuentes";
import Consumo from "./vistas/Consumo";
import Chat from "./vistas/Chat";
import Conversacion from "./vistas/Conversacion";
import { BarraLateral } from "@/components/barra-lateral";
import { SidebarToggleIcon } from "@/components/unlumen-ui/sidebar-toggle-icon";
import { cn } from "@/lib/utils";

type Contexto = {
  yo: Yo; verFuente: (bloqueId: number, cita?: string) => void; refrescarCasos: () => void; version: number;
  casos: TExpediente[]; chats: TConversacion[];
};
const Ctx = createContext<Contexto | null>(null);
export const useApp = () => useContext(Ctx)!;

const LATERAL_KEY = "lateral-abierta";
const leerLateral = () => {
  try {
    return localStorage.getItem(LATERAL_KEY) !== "false";
  } catch {
    return true;
  }
};
const hoy = () => new Date().toLocaleDateString("en-CA");

export default function App() {
  const [yo, setYo] = useState<Yo | null | undefined>(undefined);
  const [fuente, setFuente] = useState<{ id: number; cita?: string } | null>(null);
  const [abierta, setAbierta] = useState(leerLateral);
  const [movil, setMovil] = useState(false);
  const [casos, setCasos] = useState<TExpediente[]>([]);
  const [chats, setChats] = useState<TConversacion[]>([]);
  const [version, setVersion] = useState(0);
  const [urgentes, setUrgentes] = useState(0);
  const ruta = useRuta();

  const cargar = useCallback(() => api.get<Yo>("/api/yo").then(setYo, () => setYo(null)), []);
  const refrescarCasos = useCallback(() => {
    api.get<TExpediente[]>("/api/expedientes").then((l) => setCasos(l.filter((e) => e.estado === "abierto")), () => {});
    api.get<TConversacion[]>("/api/conversaciones").then(setChats, () => {});
    api.get<EventoAgenda[]>("/api/agenda").then((l) => setUrgentes(l.filter((v) => v.fecha <= hoy()).length), () => {});
  }, []);
  useEffect(() => {
    cuandoSeVenzaLaSesion(() => setYo(null));
    cargar();
  }, [cargar]);
  useEffect(() => { if (yo) refrescarCasos(); }, [yo, refrescarCasos, ruta[0], ruta[1]]);
  // Los nombres que pone la IA llegan solos: se refresca la barra cada tanto mientras la pestaña está a la vista.
  useEffect(() => {
    if (!yo) return;
    const t = setInterval(() => { if (document.visibilityState === "visible") refrescarCasos(); }, 8000);
    return () => clearInterval(t);
  }, [yo, refrescarCasos]);
  useEffect(() => setMovil(false), [ruta.join("/")]);

  if (yo === undefined) return null;
  if (yo === null) return <Entrar alEntrar={cargar} />;

  const alternar = () => {
    if (window.matchMedia("(max-width: 767px)").matches) return setMovil((v) => !v);
    setAbierta((v) => {
      try { localStorage.setItem(LATERAL_KEY, String(!v)); } catch { /* sin almacenamiento: no importa */ }
      return !v;
    });
  };
  const salir = async () => {
    await api.post("/api/salir").catch(() => {});
    setYo(null);
  };

  const [seccion, id] = ruta;
  const vista = (() => {
    switch (seccion) {
      case "investigaciones": return <Investigacion id={id} key={id} />;
      case "expedientes": return id ? <Expediente id={id} key={id} /> : <Expedientes />;
      case "chat": return <Chat documentoId={id} key={id} />;
      case "conversaciones": return <Conversacion id={id} key={id} />;
      case "agenda": return <Agenda />;
      case "fuentes": return <Fuentes />;
      case "consumo": return yo.rol === "admin" ? <Consumo /> : <Investigar />;
      default: return <Investigar expedienteInicial={ruta[1]} />;
    }
  })();
  const lateral = (
    <BarraLateral yo={yo} seccion={seccion} id={id} proyectos={casos} chats={chats} urgentes={urgentes}
                  refrescar={() => { refrescarCasos(); setVersion((v) => v + 1); }} alSalir={salir} />
  );

  return (
    <Ctx.Provider value={{ yo, verFuente: (i, cita) => setFuente({ id: i, cita }), refrescarCasos, version, casos, chats }}>
      <div className="flex h-dvh overflow-hidden bg-background text-foreground">
        <AnimatePresence initial={false}>
          {abierta && (
            <motion.div key="lateral" className="hidden h-full overflow-hidden md:block"
                        initial={{ width: 0, opacity: 0 }} animate={{ width: "auto", opacity: 1 }} exit={{ width: 0, opacity: 0 }}
                        transition={{ type: "spring", stiffness: 380, damping: 36 }}>
              {lateral}
            </motion.div>
          )}
        </AnimatePresence>
        <AnimatePresence>
          {movil && (
            <>
              <motion.div key="velo" className="fixed inset-0 z-40 bg-black/30 md:hidden" onClick={() => setMovil(false)}
                          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
              <motion.div key="lateral-movil" className="fixed inset-y-0 left-0 z-50 shadow-2xl md:hidden"
                          initial={{ x: "-100%" }} animate={{ x: 0 }} exit={{ x: "-100%" }}
                          transition={{ type: "spring", stiffness: 380, damping: 36 }}>
                {lateral}
              </motion.div>
            </>
          )}
        </AnimatePresence>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="relative z-30 flex h-14 shrink-0 items-center gap-1 border-b border-border bg-background/85 px-2 backdrop-blur md:px-4">
            <button type="button" onClick={alternar} aria-label={abierta ? "Ocultar el menú lateral" : "Mostrar el menú lateral"}
                    className="grid size-9 place-items-center rounded-md text-foreground/70 transition-colors hover:bg-accent hover:text-foreground">
              <SidebarToggleIcon isOpen={movil || abierta} className="size-5" />
            </button>
            <div className="ml-auto flex items-center gap-2 text-xs">
              <span className="hidden items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 font-medium text-amber-800 lg:inline-flex dark:text-amber-200">
                <span className="size-1.5 rounded-full bg-amber-500" />Prueba · solo casos ficticios
              </span>
              <span className={cn("rounded-full border px-2.5 py-1 font-medium",
                                  yo.ia === "simulado" ? "border-border text-muted-foreground" : "border-emerald-500/30 text-emerald-700 dark:text-emerald-300")}>
                IA {yo.ia === "simulado" ? "simulada" : "real"}
              </span>
            </div>
          </header>
          <main className="flex-1 overflow-y-auto">
            <div className="contenido mx-auto">{vista}</div>
          </main>
        </div>
      </div>
      {fuente && <PanelFuente bloqueId={fuente.id} cita={fuente.cita} alCerrar={() => setFuente(null)} />}
    </Ctx.Provider>
  );
}
