import { useState, type FormEvent } from "react";
import { BadgeCheck, LockKeyhole, Scale, ScrollText } from "lucide-react";
import { api, ErrorApi } from "../api";

const CAMPO = "w-full rounded-lg border border-border bg-background px-3 py-2.5 text-[15px] text-foreground placeholder:text-muted-foreground/60 focus:border-[#3a3a40]";

export default function Entrar({ alEntrar }: { alEntrar: () => void }) {
  const [usuario, setUsuario] = useState("");
  const [clave, setClave] = useState("");
  const [error, setError] = useState("");
  const [enviando, setEnviando] = useState(false);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setEnviando(true);
    try {
      await api.post("/api/entrar", { usuario, clave });
      alEntrar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo entrar.");
      setClave("");
    } finally {
      setEnviando(false);
    }
  };

  return (
    <div className="entrada grid min-h-dvh place-items-stretch bg-background p-0 lg:grid-cols-[1.1fr_1fr]">
      {/* Marca: trama fina y un resplandor cobre, sin imágenes externas. */}
      <aside className="relative hidden overflow-hidden border-r border-border bg-[#050506] p-12 lg:flex lg:flex-col">
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-[0.35]
             [background-image:linear-gradient(to_right,rgb(255_255_255/5%)_1px,transparent_1px),linear-gradient(to_bottom,rgb(255_255_255/5%)_1px,transparent_1px)]
             [background-size:44px_44px] [mask-image:radial-gradient(ellipse_at_30%_40%,black,transparent_75%)]" />
        <div aria-hidden="true" className="pointer-events-none absolute -left-24 top-1/3 size-[420px] rounded-full bg-accent-pro/10 blur-3xl" />
        <div className="relative flex items-center gap-3">
          <span className="grid size-10 place-items-center rounded-xl bg-primary text-primary-foreground"><Scale className="size-5" /></span>
          <span className="font-serif text-xl font-semibold text-foreground">Asistente legal</span>
        </div>
        <div className="relative mt-auto max-w-md">
          <p className="m-0 font-serif text-[2.1rem] font-semibold leading-tight tracking-tight text-foreground">
            Cada respuesta, con su fuente a la vista.
          </p>
          <ul className="mt-8 grid list-none gap-4 p-0 text-[15px] text-muted-foreground">
            <li className="flex gap-3"><ScrollText className="mt-0.5 size-4 shrink-0 text-accent-pro" />Cita literal de la norma, el fallo o el mensaje del chat.</li>
            <li className="flex gap-3"><BadgeCheck className="mt-0.5 size-4 shrink-0 text-accent-pro" />Controles automáticos y un verificador independiente.</li>
            <li className="flex gap-3"><LockKeyhole className="mt-0.5 size-4 shrink-0 text-accent-pro" />Bases cifradas y acceso con usuario propio.</li>
          </ul>
        </div>
        <p className="relative mb-0 mt-10 text-xs text-muted-foreground/70">Estudio · San Juan</p>
      </aside>

      <main className="flex items-center justify-center px-5 py-12">
        <form className="w-full max-w-sm" onSubmit={enviar}>
          <div className="mb-8 lg:hidden">
            <span className="grid size-10 place-items-center rounded-xl bg-primary text-primary-foreground"><Scale className="size-5" /></span>
          </div>
          <h1 className="m-0 font-serif text-[1.75rem] font-semibold tracking-tight">Entrar</h1>
          <p className="mb-7 mt-1.5 text-sm text-muted-foreground">Entorno de prueba: solo casos ficticios.</p>
          <div className="grid gap-4">
            <label className="grid gap-1.5 text-sm font-medium">Usuario
              <input className={CAMPO} type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus
                     value={usuario} onChange={(e) => setUsuario(e.target.value)} />
            </label>
            <label className="grid gap-1.5 text-sm font-medium">Contraseña
              <input className={CAMPO} type="password" autoComplete="current-password" required value={clave} onChange={(e) => setClave(e.target.value)} />
            </label>
            {error && <div className="error" role="alert">{error}</div>}
            <button data-slot="entrar" disabled={enviando}
                    className="mt-1 inline-flex w-full items-center justify-center rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50">
              {enviando ? "Entrando…" : "Entrar"}
            </button>
          </div>
        </form>
      </main>
    </div>
  );
}
