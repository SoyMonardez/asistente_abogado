import { useEffect, useState } from "react";
import { AudioLines, CircleCheck, FlaskConical, Scale } from "lucide-react";
import { motion } from "motion/react";
import { api, usd, type Bolsa } from "../api";
import { Encabezado } from "@/components/pagina";
import { cn } from "@/lib/utils";

const BOLSAS: Record<string, { nombre: string; texto: string; icono: React.ElementType }> = {
  abogada: { nombre: "Uso de la abogada", texto: "Lo que consulta la abogada.", icono: Scale },
  interna: { nombre: "Pruebas internas", texto: "Lo que se prueba con cuentas de administración.", icono: FlaskConical },
  voz: { nombre: "Voz", texto: "Respuestas leídas en voz alta (ElevenLabs).", icono: AudioLines },
};

const FUNCIONES: Record<string, string> = {
  investigar: "Investigación normal", investigar_profundo: "Investigación profunda", investigar_intermedio: "Investigación intermedia",
  analizar: "Análisis del caso", corregir: "Corrección de citas", verificar: "Verificación de citas", presentar: "Redacción de la respuesta",
  conversar: "Charla", marcar: "Repaso del expediente", nombrar: "Nombres automáticos", afinar: "Afinado del dictado",
  leer_imagen: "Lectura de fotos y escaneos", explorar_web: "Búsqueda en la web", clasificar: "Clasificación", voz_lectura: "Lectura en voz alta",
};
const MODELOS: Record<string, string> = {
  "claude-opus-5-5": "Claude Opus 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5", "claude-haiku-5-5": "Claude Haiku 5.5",
};

type BolsaConDatos = Bolsa & { hoy: number; investigaciones: { cantidad: number; costo: number } };
type Tramo = { hasta: number | null; entrada: number; salida: number; cache_lectura: number; cache_escritura: number };
type Precios = { modelos: Record<string, Tramo[]>; funciones: Record<string, string>; voz_usd_por_mil_caracteres: number };

export default function Consumo() {
  const [bolsas, setBolsas] = useState<BolsaConDatos[] | null>(null);
  const [precios, setPrecios] = useState<Precios | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.get<BolsaConDatos[]>("/api/admin/consumo").then(setBolsas, (e) => setError(e.message));
    api.get<Precios>("/api/admin/precios").then(setPrecios, () => {});
  }, []);
  const suma = (f: (b: BolsaConDatos) => number) => bolsas?.reduce((a, b) => a + f(b), 0) ?? 0;
  const consultas = suma((b) => b.investigaciones.cantidad);
  const promedio = consultas ? suma((b) => b.investigaciones.costo) / consultas : 0;

  return (
    <>
      <Encabezado rotulo="Administración" titulo="Consumo"
                  descripcion="Cuánto se gastó en IA y en voz, con qué se calcula y en qué se fue." />
      {error && <p className="error">{error}</p>}

      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Dato titulo="Gastado hoy" valor={bolsas ? usd(suma((b) => b.hoy)) : "…"} />
        <Dato titulo="Gastado en total" valor={bolsas ? usd(suma((b) => b.comprometido)) : "…"} />
        <Dato titulo="Promedio por investigación" valor={bolsas ? (consultas ? usd(promedio) : "—") : "…"}
              nota={consultas ? `${consultas} investigaci${consultas === 1 ? "ón" : "ones"} · las charlas cuestan centavos` : "Todavía no hay investigaciones"} />
      </div>

      <section className="mb-6 rounded-2xl border border-emerald-500/20 bg-emerald-500/[0.04] p-5">
        <h2 className="m-0 flex items-center gap-2 font-sans text-[15px] font-semibold">
          <CircleCheck className="size-4 text-emerald-400" aria-hidden="true" />¿Es real este número?
        </h2>
        <ul className="mb-0 mt-3 grid gap-2 pl-5 text-sm leading-relaxed text-muted-foreground">
          <li>Sí. Cada llamada a Claude devuelve cuántos tokens usó de verdad (lo que lee, lo que escribe y lo que reutiliza de la caché).
            Ese uso se multiplica por los precios oficiales de Anthropic, que están abajo y se revisaron el 4 de diciembre de 2026.</li>
          <li>La voz se cobra por caracteres leídos, a la tarifa de ElevenLabs. El dictado y la transcripción de audios corren en este servidor: no cuestan.</li>
          <li>Mientras una consulta está en curso, se cuenta su peor caso. Al terminar se ajusta a lo real, así que el número puede bajar un poco.</li>
          <li>La factura oficial está en la consola de Claude (sección de uso y costos). Puede haber diferencias de centavos por redondeo o por la hora de corte del día.</li>
          <li>Ya no hay tope diario: la herramienta no se frena. Cada consulta tiene un freno propio, para que una falla no gaste de más.
            El techo de gasto real se fija en la consola de Claude.</li>
        </ul>
      </section>

      <div className="grid gap-4 md:grid-cols-3">
        {bolsas?.map((b, i) => {
          const parte = b.total ? Math.min(100, (b.comprometido / b.total) * 100) : 0;
          const { nombre, texto, icono: Icono } = BOLSAS[b.bolsa] ?? { nombre: b.bolsa, texto: "", icono: Scale };
          const funciones = Object.entries(b.por_funcion).sort((x, y) => (y[1].costo ?? 0) - (x[1].costo ?? 0));
          return (
            <motion.section key={b.bolsa} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05 }}
                            className="flex flex-col rounded-2xl border border-border bg-card p-5">
              <div className="flex items-center gap-2.5 text-sm font-medium text-foreground">
                <Icono className="size-4 text-accent-pro" aria-hidden="true" />{nombre}
              </div>
              <p className="m-0 mt-1 text-xs text-muted-foreground">{texto}</p>
              <p className="m-0 mt-3 font-serif text-[1.7rem] font-semibold tracking-tight">{usd(b.comprometido)}</p>
              <p className="m-0 text-xs text-muted-foreground">hoy {usd(b.hoy)} · referencia {usd(b.total)} ({Math.round(parte)}%)</p>
              <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted" role="meter" aria-valuemin={0} aria-valuemax={100}
                   aria-valuenow={Math.round(parte)} aria-label={`Porcentaje de la referencia de ${nombre}`}>
                <motion.div className={cn("h-full rounded-full", parte >= 100 ? "bg-red-400" : parte >= 80 ? "bg-amber-400" : "bg-accent-pro")}
                            initial={{ width: 0 }} animate={{ width: `${parte}%` }} transition={{ type: "spring", stiffness: 120, damping: 20 }} />
              </div>
              {b.alertas.length > 0 && <p className="m-0 mt-2 text-xs text-amber-300">Avisos de gasto: {b.alertas.map((a) => `${a}%`).join(", ")} de la referencia (no frena).</p>}
              {funciones.length > 0 ? (
                <table className="mt-4 w-full border-t border-border pt-3 text-xs">
                  <thead><tr className="text-left text-muted-foreground">
                    <th className="pb-1 pt-3 font-medium">En qué</th><th className="pb-1 pt-3 text-right font-medium">Veces</th>
                    <th className="pb-1 pt-3 text-right font-medium">Total</th>
                  </tr></thead>
                  <tbody>
                    {funciones.map(([f, v]) => (
                      <tr key={f} title={v.llamadas ? `Promedio por vez: ${usd((v.costo ?? 0) / v.llamadas)}` : undefined}>
                        <td className="py-0.5 pr-2 text-muted-foreground">{FUNCIONES[f] ?? f}</td>
                        <td className="py-0.5 text-right tabular-nums text-muted-foreground">{v.llamadas}</td>
                        <td className="whitespace-nowrap py-0.5 pl-2 text-right tabular-nums text-foreground">{usd(v.costo ?? 0)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <p className="m-0 mt-4 border-t border-border pt-3 text-xs text-muted-foreground">Sin gastos todavía.</p>}
            </motion.section>
          );
        })}
      </div>

      {precios && (
        <section className="mt-6 rounded-2xl border border-border bg-card p-5">
          <h2 className="m-0 font-sans text-[15px] font-semibold">Precios con los que se calcula</h2>
          <p className="mb-3 mt-1 text-sm text-muted-foreground">En dólares por millón de tokens (un token es un pedazo de palabra).</p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-muted-foreground">
                <th className="pb-2 font-medium">Modelo</th><th className="pb-2 text-right font-medium">Lee</th>
                <th className="pb-2 text-right font-medium">Escribe</th><th className="pb-2 text-right font-medium">Relee de la caché</th>
                <th className="pb-2 pl-4 font-medium">Se usa para</th>
              </tr></thead>
              <tbody>
                {Object.entries(precios.modelos).map(([m, tramos]) => tramos.map((t, i) => (
                  <tr key={`${m}-${i}`} className="border-t border-border align-top">
                    <td className="py-2 pr-2">{MODELOS[m] ?? m}{tramos.length > 1 && <span className="block text-xs text-muted-foreground">
                      {t.hasta ? `hasta ${t.hasta.toLocaleString("es-AR")} tokens` : "pedidos más largos"}</span>}</td>
                    <td className="whitespace-nowrap py-2 pl-3 text-right tabular-nums">US$ {t.entrada.toFixed(2)}</td>
                    <td className="whitespace-nowrap py-2 pl-3 text-right tabular-nums">US$ {t.salida.toFixed(2)}</td>
                    <td className="whitespace-nowrap py-2 pl-3 text-right tabular-nums">US$ {t.cache_lectura.toFixed(2)}</td>
                    <td className="py-2 pl-4 text-xs text-muted-foreground">{i === 0 && Object.entries(precios.funciones)
                      .filter(([, mod]) => mod === m).map(([f]) => FUNCIONES[f] ?? f).join(", ")}</td>
                  </tr>
                )))}
              </tbody>
            </table>
          </div>
          <p className="mb-0 mt-3 text-xs text-muted-foreground">Voz: US$ {precios.voz_usd_por_mil_caracteres.toFixed(2)} cada mil caracteres leídos.</p>
        </section>
      )}
    </>
  );
}

function Dato({ titulo, valor, nota }: { titulo: string; valor: string; nota?: string }) {
  return (
    <div className="rounded-2xl border border-border bg-card px-5 py-4">
      <p className="m-0 text-xs font-medium uppercase tracking-[0.12em] text-muted-foreground">{titulo}</p>
      <p className="m-0 mt-1 font-serif text-[1.9rem] font-semibold tracking-tight">{valor}</p>
      {nota && <p className="m-0 text-xs text-muted-foreground">{nota}</p>}
    </div>
  );
}
