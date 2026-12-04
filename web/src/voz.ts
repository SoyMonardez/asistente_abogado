import { api, ErrorApi, type Trabajo } from "./api";
import { Detector } from "./detector";

export async function transcribir(audio: Blob, vigente: () => boolean) {
  const datos = new FormData();
  datos.append("archivo", audio, "pregunta.webm");
  type Dictado = { texto: string; simulado: boolean; literal?: string };
  try {
    const r = await api.post<Dictado>("/api/voz/turno", datos);
    if (vigente()) return r;
  } catch (e) {
    // Servidor anterior aún en ejecución. No repetir pedidos que pudieron procesarse.
    if (!(e instanceof ErrorApi && e.estado === 404)) throw e;
    if (!vigente()) return;
    const { trabajo } = await api.post<{ trabajo: string }>("/api/voz/dictado", datos);
    const limite = performance.now() + 180000;
    while (vigente() && performance.now() < limite) {
      await pausa(350);
      if (!vigente()) return;
      const t = await api.get<Trabajo>(`/api/trabajos/${trabajo}`);
      if (t.estado === "completado") return vigente() ? t.resultado as unknown as Dictado : undefined;
      if (t.estado === "fallido" || t.estado === "cancelado") throw new Error(t.error || "Falló el dictado.");
    }
    if (vigente()) throw new Error("El dictado tardó demasiado.");
  }
}

const pausa = (ms: number) => new Promise(r => setTimeout(r, ms));

// Desde el inicio se puede abrir un chat directo en conversación por voz: el chat la arranca al abrirse.
let vozAlEntrar: string | null = null;
export const entrarConVoz = (id: string) => { vozAlEntrar = id; };
export function tomarVozAlEntrar(id: string) {
  const si = vozAlEntrar === id;
  if (si) vozAlEntrar = null;
  return si;
}

// Cortar una lectura también corta la descarga: el servidor deja de pedir audio.
function detener(el: HTMLAudioElement) {
  el.onended = el.onerror = el.onplaying = null;
  el.pause();
  el.removeAttribute("src");
  el.load();
}

// Si la frase queda colgada ("...y", "...porque"), se espera más antes de dar el turno por terminado.
const COLGADAS = new Set(("y o u e ni pero que porque pues entonces aunque si cuando como donde de del a al en con " +
  "por para sin sobre hasta desde entre la el los las lo le les un una unos unas mi tu su sus este esta eh em mm mmm " +
  "o sea tipo bueno digamos más muy").split(" "));
export function fraseColgada(texto: string) {
  const ultima = texto.trim().toLowerCase().replace(/[.,;:!?¡¿…]+$/u, "").split(/\s+/).pop() ?? "";
  return !texto.trim() || /[,;:]$/.test(texto.trim()) || COLGADAS.has(ultima);
}

// Distintas formas de decir "esperá", para que no suene siempre igual.
const VARIANTES: Record<string, string[]> = {
  viendo: ["viendo", "aver", "dejame"], busco: ["busco", "reviso", "segundo"],
  buscando: ["buscando", "segundo", "reviso"], analizando: ["analizando", "leyendo", "casi"],
};
const elegir = (clave: string, menos?: string) => {
  const opciones = (VARIANTES[clave] ?? [clave]).filter(o => o !== menos);
  return opciones[Math.floor(Math.random() * opciones.length)] ?? clave;
};

export type Fase = "Conectando…" | "Te escucho" | "Grabando…" | "Transcribiendo…" |
  "Pensando…" | "Buscando fuentes…" | "Analizando…" | "Preparando voz…" | "Leyendo en voz alta";

export class SesionVoz {
  private contexto = new AudioContext();
  private detector = new Detector();
  private flujo?: MediaStream;
  private grabadora?: MediaRecorder;
  private fuente?: HTMLAudioElement;
  private intervalo?: number;
  private fase: Fase = "Conectando…";
  private cerrada = false;
  private muda = false;
  private grabando = false;
  private transcripciones = 0;
  private cadena = Promise.resolve();
  private pendientes: string[] = [];
  private procesando = false;
  private respuesta?: string;
  private generacion = 0;
  private aviso?: AudioBufferSourceNode;
  private avisoLocal?: SpeechSynthesisUtterance;
  private avisos = new Map<string, Promise<AudioBuffer>>();
  private ultimoAviso = -Infinity;
  private indice = 0;
  // Texto que se va reconociendo mientras se habla. Se reemplaza entero en cada parcial: así se corrige solo.
  private interino = "";
  private interinoDe?: MediaRecorder;
  private parciales = false;
  private parcialEnCurso = false;
  private ultimoParcial = 0;
  cambiar!: (fase: Fase) => void;
  preguntar!: (texto: string) => void;
  actualizar!: () => Promise<void>;
  borrador!: (texto: string, interino: string) => void;
  fallo!: (mensaje: string, borrador?: string) => void;

  private estado(fase: Fase) {
    this.fase = fase;
    this.mostrar();
  }

  private mostrar() {
    if (this.cerrada) return;
    this.cambiar(this.grabando ? "Grabando…" : this.transcripciones ? "Transcribiendo…" : this.fase);
    this.borrador(this.pendientes.join(" "), this.interino);
  }

  // Los avisos son frases fijas de la misma voz. Nunca forman parte de la consulta.
  private async comentar(clave: string, vigente: () => boolean) {
    if (this.cerrada || this.muda || this.fuente || this.aviso || performance.now() - this.ultimoAviso < 7500) return;
    this.ultimoAviso = performance.now();
    try {
      if (!this.avisos.has(clave)) {
        this.avisos.set(clave, api.binario("/api/voz/aviso/" + encodeURIComponent(clave))
          .then(blob => blob.arrayBuffer()).then(b => this.contexto.decodeAudioData(b)));
      }
      const buffer = await this.avisos.get(clave)!;
      if (this.cerrada || this.muda || this.fuente || this.aviso || !vigente()) return;
      const fuente = this.aviso = this.contexto.createBufferSource();
      const volumen = this.contexto.createGain();
      volumen.gain.value = .62;
      fuente.buffer = buffer;
      fuente.connect(volumen).connect(this.contexto.destination);
      fuente.onended = () => { if (this.aviso === fuente) this.aviso = undefined; };
      fuente.start();
    } catch (e) {
      this.avisos.delete(clave);
      if (!(e instanceof ErrorApi && e.estado === 404) || !("speechSynthesis" in window)) return;
      if (this.cerrada || this.muda || this.fuente || !vigente() || speechSynthesis.speaking) return;
      const voz = speechSynthesis.getVoices().find(v => v.localService && v.lang.startsWith("es"));
      if (!voz) return;
      const frases: Record<string, string> = {
        "ajá": "Ajá.", mmm: "Mmm.", escucho: "Te escucho.", claro: "Claro, te escucho.",
        entiendo: "Entiendo.", busco: "Ya lo busco.", buscando: "Estoy buscando, ya te digo.",
        analizando: "Lo estoy analizando.", viendo: "Lo estoy viendo.", aver: "A ver…", dejame: "Dejame ver.",
        segundo: "Dame un segundito.", reviso: "Dale, lo reviso.", leyendo: "Lo estoy leyendo, ya te cuento.",
        casi: "Ya casi lo tengo.",
      };
      const frase = this.avisoLocal = new SpeechSynthesisUtterance(frases[clave]);
      frase.voice = voz;
      frase.volume = .6;
      frase.onend = frase.onerror = () => { if (this.avisoLocal === frase) this.avisoLocal = undefined; };
      speechSynthesis.speak(frase);
    }
  }

  private cortarAviso() {
    if (this.avisoLocal) {
      this.avisoLocal = undefined;
      speechSynthesis.cancel();
    }
    this.aviso?.stop();
    this.aviso = undefined;
  }

  async iniciar() {
    void api.post<{ parciales?: boolean }>("/api/voz/preparar")
      .then(r => { this.parciales = !!r.parciales; })
      .catch(() => window.speechSynthesis?.getVoices());
    await this.contexto.resume();
    if (this.cerrada) return;
    const flujo = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    });
    if (this.cerrada) return flujo.getTracks().forEach(t => t.stop());
    this.flujo = flujo;
    flujo.getAudioTracks()[0].enabled = !this.muda;
    flujo.getAudioTracks()[0].onended = () => this.fallo("Se desconectó el micrófono.");
    const entrada = this.contexto.createMediaStreamSource(flujo);
    const medidor = this.contexto.createAnalyser();
    medidor.fftSize = 2048;
    entrada.connect(medidor);
    // El retardo conserva el comienzo de la frase mientras se confirma que hay voz.
    const demora = this.contexto.createDelay();
    demora.delayTime.value = .32;
    const destino = this.contexto.createMediaStreamDestination();
    entrada.connect(demora).connect(destino);
    const muestras = new Float32Array(medidor.fftSize);
    let comienzo = 0, proximoAviso = 0;
    let partesActuales: Blob[] = [];
    this.estado("Te escucho");
    this.intervalo = window.setInterval(() => {
      if (!flujo.getAudioTracks()[0].enabled) return;
      medidor.getFloatTimeDomainData(muestras);
      const rms = Math.sqrt(muestras.reduce((s, v) => s + v * v, 0) / muestras.length);
      const evento = this.detector.medir(rms, performance.now(), !!this.fuente || !!this.aviso || !!this.avisoLocal);
      if (evento === "inicio") {
        this.grabando = true;
        this.interrumpir();
        try {
          const r = this.grabadora = new MediaRecorder(destino.stream);
          r.onerror = () => this.fallo("No se pudo grabar la pregunta.");
          const partes: Blob[] = [];
          r.ondataavailable = e => partes.push(e.data);
          r.onstop = () => {
            if (this.cerrada) return;
            const audio = new Blob(partes, { type: r.mimeType });
            this.cadena = this.cadena.then(() => this.procesar(audio, r));
          };
          comienzo = performance.now();
          proximoAviso = comienzo + 3100;
          this.interino = "";
          this.interinoDe = r;
          this.detector.espera = 900;
          // En trozos: cada parcial manda lo grabado hasta ahora y el reconocedor rehace el texto con más contexto.
          r.start(250);
          partesActuales = partes;
          this.mostrar();
        } catch { this.fallo("El navegador no pudo iniciar la grabación."); }
      }
      const ahora = performance.now();
      if (this.grabando && this.parciales && !this.parcialEnCurso && this.grabadora && partesActuales.length &&
          ahora - comienzo >= 700 && ahora - this.ultimoParcial >= 650 && ahora - comienzo < 45000) {
        void this.parcial(this.grabadora, partesActuales.slice());
      }
      if (this.grabando && performance.now() >= proximoAviso) {
        proximoAviso += 12500;
        const r = this.grabadora;
        const frase = ["ajá", "mmm", "escucho", "claro"][this.indice++ % 4];
        void this.comentar(frase, () => this.grabando && this.grabadora === r);
      }
      if (this.grabando && performance.now() - comienzo >= 180000) {
        return this.fallo("Se descartó la grabación tras tres minutos sin pausa. Probá con preguntas más cortas.");
      }
      if (evento === "fin" && this.grabadora?.state === "recording") {
        this.grabando = false;
        this.transcripciones++;
        this.grabadora.stop();
        this.mostrar();
      }
    }, 25);
  }

  private async parcial(r: MediaRecorder, partes: Blob[]) {
    this.parcialEnCurso = true;
    try {
      const datos = new FormData();
      datos.append("archivo", new Blob(partes, { type: r.mimeType }), "parcial.webm");
      const p = await api.post<{ texto: string; aviso?: string | null }>("/api/voz/turno?parcial=true", datos);
      if (this.cerrada || this.grabadora !== r || !this.grabando || !p.texto) return;
      this.interino = p.texto;
      // Frase terminada: el turno se cierra rápido. Colgada ("...y", "...porque"): se espera a que siga.
      this.detector.espera = fraseColgada(p.texto) ? 1400 : 650;
      if (p.aviso) void this.comentar(p.aviso, () => this.grabando && this.grabadora === r);
      this.mostrar();
    } catch { /* si un parcial se pierde, el texto final igual llega */ }
    finally {
      this.parcialEnCurso = false;
      this.ultimoParcial = performance.now();
    }
  }

  private async procesar(audio: Blob, grabadora?: MediaRecorder) {
    if (this.cerrada) return;
    try {
      const r = await transcribir(audio, () => !this.cerrada);
      if (!r || this.cerrada) return;
      if (r.simulado) return this.fallo("Dictado de prueba. Revisá el texto antes de enviarlo.", r.texto);
      this.transcripciones--;
      if (this.interinoDe === grabadora) this.interino = "";
      if (r.texto.trim()) {
        this.pendientes.push(r.texto.trim());
        if (this.procesando && !this.grabando) {
          const turno = this.generacion;
          void this.comentar("entiendo", () => this.procesando && !this.grabando && turno === this.generacion);
        }
      }
      this.continuar();
    } catch (e) { if (!this.cerrada) this.fallo((e as Error).message); }
  }

  // Una sola consulta en curso. Las aclaraciones se agrupan en orden y usan el historial ya actualizado.
  private continuar() {
    this.mostrar();
    if (this.cerrada || this.grabando || this.transcripciones || this.procesando) return;
    if (this.pendientes.length) {
      const texto = this.pendientes.join(" ");
      if (texto.length > 4000) return this.fallo("La consulta es larga. Revisala antes de enviarla.");
      this.pendientes = [];
      this.respuesta = undefined;
      this.preguntar(texto);
    } else if (this.respuesta) {
      const id = this.respuesta;
      this.respuesta = undefined;
      void this.leer(id);
    } else if (!this.fuente) this.estado("Te escucho");
  }

  pensar() {
    this.interrumpir();
    this.procesando = true;
    this.estado("Pensando…");
  }

  async seguir(id: string, completado: boolean) {
    const inicio = performance.now();
    let desde = 0, avisos = 0, proximo = 2200, anterior = "", etapa = "";
    try {
      while (!this.cerrada && !completado) {
        await pausa(performance.now() - inicio < 8000 ? 200 : 700);
        if (this.cerrada) return;
        const t = await api.get<Trabajo>(`/api/trabajos/${id}?desde=${desde}`);
        if (this.cerrada) return;
        if (t.estado === "fallido" || t.estado === "cancelado") {
          await this.actualizar();
          if (!this.cerrada) this.fallo(t.error || "La consulta fue cancelada.");
          return;
        }
        completado = t.estado === "completado";
        for (const e of t.eventos) {
          desde = e.id;
          if (e.tipo === "pensando" && !etapa) etapa = "viendo";
          if (e.tipo === "buscando" || e.tipo === "trayendo") etapa = "buscando";
          if (["leyendo", "verificando", "validando", "presentando"].includes(e.tipo)) etapa = "analizando";
          if (e.tipo === "pensando" && Number(e.datos.vuelta) > 0) etapa = "investigando";
        }
        if (completado) break;
        if (etapa && etapa !== "viendo") this.estado(etapa === "buscando" ? "Buscando fuentes…" : "Analizando…");
        const demora = performance.now() - inicio;
        // Como en una charla: un comentario al rato y, si tarda, otro distinto cada tanto (tres como mucho).
        if (avisos < 3 && demora > proximo && !this.grabando && !this.transcripciones && etapa &&
            (etapa !== "viendo" || demora > 4000)) {
          avisos++;
          proximo = demora + 13000;
          const grupo = etapa === "buscando" ? "buscando" : etapa === "investigando" ? "busco" :
            etapa === "analizando" ? "analizando" : "viendo";
          const clave = anterior = elegir(avisos === 1 ? grupo : "analizando", anterior);
          const turno = this.generacion, origen = etapa;
          void this.comentar(clave, () => this.procesando && turno === this.generacion && !this.grabando &&
            (avisos > 1 || etapa === origen));
        }
      }
      if (this.cerrada) return;
      void this.actualizar();
      this.procesando = false;
      this.respuesta = id;
      this.continuar();
    } catch (e) { if (!this.cerrada) this.fallo((e as Error).message); }
  }

  // La respuesta se escucha en streaming: suena con el primer trozo de audio, sin esperar a que esté entero.
  private leer(id: string) {
    const turno = ++this.generacion;
    this.estado("Preparando voz…");
    this.reproducir(`/api/investigaciones/${id}/voz?vivo=1`, turno, () => void this.leerEntero(id, turno));
  }

  // Si el streaming falla antes de sonar, se pide el audio entero: así llega también el motivo si no se puede leer.
  private async leerEntero(id: string, turno: number) {
    try {
      const audio = await api.binario(`/api/investigaciones/${id}/voz`);
      if (this.cerrada || turno !== this.generacion) return;
      this.reproducir(URL.createObjectURL(audio), turno,
        () => this.fallo("La respuesta está en el chat. No se pudo reproducir el audio."));
    } catch (e) {
      if (!this.cerrada && turno === this.generacion) this.fallo("La respuesta está en el chat. " + (e as Error).message);
    }
  }

  private reproducir(src: string, turno: number, alFallar: () => void) {
    const el = new Audio();
    let empezo = false;
    const vigente = () => !this.cerrada && turno === this.generacion && this.fuente === el;
    const soltar = () => { if (src.startsWith("blob:")) URL.revokeObjectURL(src); };
    el.onplaying = () => {
      if (!vigente()) return;
      empezo = true;
      this.cortarAviso();
      this.estado("Leyendo en voz alta");
    };
    el.onended = () => {
      soltar();
      if (this.fuente !== el) return;
      this.fuente = undefined;
      if (!this.cerrada) this.estado("Te escucho");
    };
    el.onerror = () => {
      soltar();
      if (!vigente()) return;
      this.fuente = undefined;
      if (empezo) this.estado("Te escucho"); else alFallar();
    };
    // Por el mismo contexto de audio que el resto: el cancelador de eco del micrófono la reconoce igual.
    try { this.contexto.createMediaElementSource(el).connect(this.contexto.destination); } catch { /* sale por la salida común */ }
    this.fuente = el;
    el.src = src;
    el.play().catch((e: DOMException) => {
      if (e.name !== "AbortError" && vigente()) {
        this.fuente = undefined;
        alFallar();
      }
    });
  }

  interrumpir() {
    this.generacion++;
    this.cortarAviso();
    if (this.fuente) {
      detener(this.fuente);
      this.fuente = undefined;
    }
    if (!this.procesando) this.estado("Te escucho");
  }

  silenciar(muda: boolean) {
    this.muda = muda;
    this.flujo?.getTracks().forEach(t => { t.enabled = !muda; });
    if (!muda) return;
    this.cortarAviso();
    this.detector.reiniciar();
    if (this.grabando) {
      this.descartar();
      this.continuar();
    }
  }

  private descartar() {
    if (this.grabadora?.state === "recording") {
      this.grabadora.onstop = null;
      this.grabadora.stop();
    }
    this.grabando = false;
  }

  cerrar() {
    this.cerrada = true;
    clearInterval(this.intervalo);
    this.cortarAviso();
    this.descartar();
    if (this.fuente) detener(this.fuente);
    this.flujo?.getTracks().forEach(t => t.stop());
    void this.contexto.close();
    return this.pendientes.join(" ");
  }
}
