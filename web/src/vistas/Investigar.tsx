/** Inicio: un solo cuadro para charlar, investigar, subir archivos o analizar un caso. Cada envío abre un chat. */
import { useMemo, useState } from "react";
import { BriefcaseBusiness } from "lucide-react";
import { motion } from "motion/react";

import { api, nuevaClave } from "../api";
import { useApp } from "../App";
import { Compositor, ENFOQUE, useModo } from "../componentes/Compositor";
import { ir } from "../ruta";
import { entrarConVoz } from "../voz";
import { cn } from "@/lib/utils";

function saludo(nombre: string) {
  const h = new Date().getHours();
  const parte = h < 6 ? "Buenas noches" : h < 13 ? "Buen día" : h < 20 ? "Buenas tardes" : "Buenas noches";
  return `${parte}, ${nombre.split(" ")[0]}`;
}

export default function Investigar({ expedienteInicial }: { expedienteInicial?: string }) {
  const { yo, casos, chats, refrescarCasos } = useApp();
  const [texto, setTexto] = useState("");
  const [modo, setModo] = useModo();
  const [caso, setCaso] = useState<string | null>(expedienteInicial ?? null);
  const [error, setError] = useState("");
  const [enviando, setEnviando] = useState(false);
  // Una clave por consulta: si el pedido se repite (doble clic, corte de red), no se duplica el gasto.
  const [clave, setClave] = useState(nuevaClave);

  const abrirChat = async () => (await api.post<{ id: string }>("/api/conversaciones", { expediente_id: caso })).id;
  const mandar = async (cuerpo: { texto: string; modo: string }, destino?: string | null) => {
    if (enviando) return;
    setError("");
    setEnviando(true);
    try {
      const id = (await api.post<{ id: string }>("/api/conversaciones", { expediente_id: destino === undefined ? caso : destino })).id;
      await api.post(`/api/conversaciones/${id}/preguntas`, { ...cuerpo, clave });
      setClave(nuevaClave());
      refrescarCasos();
      ir("conversaciones", id);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setEnviando(false);
    }
  };
  const conversar = async () => {
    setError("");
    try {
      const id = await abrirChat();
      entrarConVoz(id);
      refrescarCasos();
      ir("conversaciones", id);
    } catch (err) { setError((err as Error).message); }
  };

  // Los casos con chats más recientes, para retomarlos con un clic.
  const recientes = useMemo(() => {
    const vistos: string[] = [];
    for (const c of chats) if (c.expediente_id && !vistos.includes(c.expediente_id)) vistos.push(c.expediente_id);
    const orden = [...vistos, ...casos.map((c) => c.id).filter((i) => !vistos.includes(i))];
    return orden.map((i) => casos.find((c) => c.id === i)).filter(Boolean).slice(0, 4) as typeof casos;
  }, [casos, chats]);

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-9rem)] max-w-3xl flex-col justify-center pb-10">
      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, ease: "easeOut" }}>
        <h1 className="m-0 text-center font-serif text-[2.1rem] font-semibold leading-tight tracking-tight text-foreground sm:text-[2.4rem]">
          {saludo(yo.nombre)}
        </h1>
        <p className="mx-auto mb-7 mt-2 max-w-xl text-center text-[15px] leading-relaxed text-muted-foreground">
          Charlá, consultá o dictá. Cuando hace falta, el asistente investiga en la biblioteca de normas y en los archivos
          del caso, y solo te muestra lo que pasa los controles.
        </p>
        <Compositor texto={texto} setTexto={setTexto} caso={caso} alElegirCaso={setCaso} modo={modo} setModo={setModo}
                    alEnviar={() => mandar({ texto, modo })} alAnalizar={(id) => mandar({ texto: ENFOQUE, modo: "analizar" }, id)}
                    alConversar={conversar} ocupado={enviando} enviando={enviando} lado="abajo" grande autoFocus
                    placeholder="¿En qué te ayudo? Por ejemplo: ¿cuál es el plazo para reclamar la indemnización por despido?"
                    error={error} />
        {recientes.length > 0 && (
          <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
            <span className="text-xs text-muted-foreground">Seguir con</span>
            {recientes.map((c) => (
              <button key={c.id} type="button" data-slot="chip" onClick={() => setCaso(caso === c.id ? null : c.id)}
                      aria-pressed={caso === c.id}
                      className={cn("inline-flex max-w-[14rem] items-center gap-1.5 rounded-full border px-3 py-1.5 text-[13px] transition-colors",
                                    caso === c.id ? "border-accent-pro/40 bg-accent-pro/10 text-accent-pro"
                                      : "border-border text-foreground/75 hover:bg-accent hover:text-foreground")}>
                <BriefcaseBusiness className="size-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">{c.caratula}</span>
              </button>
            ))}
          </div>
        )}
        <p className="mt-6 text-center text-xs text-muted-foreground/80">
          Enter envía · Shift + Enter, otra línea · Con <b className="font-medium text-muted-foreground">+</b> subís chats de WhatsApp,
          PDF, fotos y audios al caso
        </p>
      </motion.div>
    </div>
  );
}
