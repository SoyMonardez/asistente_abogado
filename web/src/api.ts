// Cliente de la API. La sesión viaja en una cookie que el navegador maneja solo (HttpOnly).

export class ErrorApi extends Error {
  constructor(public estado: number, mensaje: string) {
    super(mensaje);
  }
}

let alPerderSesion: () => void = () => {};
export function cuandoSeVenzaLaSesion(f: () => void) {
  alPerderSesion = f;
}

function mensajeDe(cuerpo: unknown, estado: number): string {
  const d = (cuerpo as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return "Revisá los datos: hay campos incompletos o inválidos.";
  if (estado >= 500) return "El servidor no respondió bien. Probá de nuevo en un momento.";
  return "No se pudo completar el pedido.";
}

async function pedir(metodo: string, ruta: string, cuerpo?: unknown): Promise<Response> {
  const init: RequestInit = { method: metodo, credentials: "same-origin", headers: {} };
  if (cuerpo instanceof FormData) init.body = cuerpo;
  else if (cuerpo !== undefined) {
    init.body = JSON.stringify(cuerpo);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  let r: Response;
  try {
    r = await fetch(ruta, init);
  } catch {
    throw new ErrorApi(0, "No hay conexión con el servidor.");
  }
  if (r.status === 401 && ruta !== "/api/entrar") alPerderSesion();
  if (!r.ok) {
    const datos = await r.json().catch(() => null);
    throw new ErrorApi(r.status, mensajeDe(datos, r.status));
  }
  return r;
}

export const api = {
  get: async <T,>(ruta: string) => (await (await pedir("GET", ruta)).json()) as T,
  post: async <T,>(ruta: string, cuerpo?: unknown) => (await (await pedir("POST", ruta, cuerpo ?? {})).json()) as T,
  patch: async <T,>(ruta: string, cuerpo: unknown) => (await (await pedir("PATCH", ruta, cuerpo)).json()) as T,
  binario: async (ruta: string) => (await pedir("POST", ruta, {})).blob(),
  borrar: async <T,>(ruta: string) => (await (await pedir("DELETE", ruta)).json()) as T,
};

// --- tipos de la API ---
export type Yo = { nombre: string; rol: "abogada" | "admin"; entorno: string; ia: string; voz: string; transcripcion: string };

export type Evento = { id: number; tipo: string; datos: Record<string, unknown> };
export type Falla = { codigo: string; detalle: string };
export type CitaA = { bloque_id: number; texto: string };
export type AfirmacionDetalle = {
  id: string; tipo: string; etiqueta: string; seccion?: string; texto: string; texto_hablado: string; citas: CitaA[];
  estado: "aprobada" | "rechazada" | "no_verificada"; veredicto: string | null; motivo: string; fallas: Falla[];
};
export type BloqueRespuesta = { clase: string; texto: string; claim_id?: string; citas: number[] };
export type Resultado = {
  simulado: boolean; modo?: string; respuesta: BloqueRespuesta[]; plantilla: boolean; afirmaciones: AfirmacionDetalle[];
  pendientes?: string[];
  busquedas: Record<string, number>; leidos: number[];
};
export type Trabajo = {
  id: string; tipo: string; estado: "pendiente" | "en_curso" | "completado" | "fallido" | "cancelado";
  resultado: Resultado | null; error: string | null; eventos: Evento[]; pregunta?: string | null;
};
export type ItemInvestigacion = {
  id: string; estado: Trabajo["estado"]; modo: string; texto: string; expediente_id: string | null;
  creado_en: string; terminado_en: string | null;
};

export type Vigencia = { estado: string; texto: string };
export type PasajePublico = {
  pasaje: { id: number; articulo: string | null; pagina: number | null; texto: string; rol: string };
  articulo: { id: number; articulo: string | null; pagina: number | null; texto: string }[];
  fuente: {
    titulo: string; numero: string | null; tipo: string; jurisdiccion: string; primaria: boolean; oficial: boolean;
    sitio: string | null; url: string | null; fecha: string | null; tribunal: string | null; caratula: string | null;
  };
  copia: { id: string; formato: string; consultada_en: string; texto_al: string | null; metodo: string; avisos: string[] };
  vigencia: Vigencia;
};
export type PasajeExpediente = {
  pasaje: { id: number; pagina: number | null; texto: string };
  documento: { id: string; nombre: string; origen: string; formato: string };
  expediente: { id: string; caratula: string };
};
export type ResultadoBusqueda = { bloque_id: number; version_id: string; fuente_id: string; titulo: string; articulo: string | null; texto: string };

export type Expediente = {
  id: string; caratula: string; numero: string | null; fuero: string | null; jurisdiccion: string;
  estado: "abierto" | "archivado"; creado_en: string;
};
export type DocumentoExp = {
  id: string; nombre: string; origen: string; formato: string; avisos: string[]; creado_en: string; bloques: number;
  deriva_de: string | null; lectura: { id: string; estado: Trabajo["estado"]; error: string | null } | null;
};
export type Nota = { id: string; texto: string; creada_en: string };
export type EventoAgenda = {
  id: string; titulo: string; fecha: string; tipo: "vencimiento" | "audiencia" | "recordatorio"; hecho: boolean;
  expediente_id: string | null; caratula: string | null;
};
export type GrabacionExp = {
  id: string; nombre: string; formato: string; creada_en: string; documento_id: string | null;
  trabajo: { id: string; estado: Trabajo["estado"]; error: string | null } | null;
};
export type DetalleExpediente = {
  expediente: Expediente; documentos: DocumentoExp[]; notas: Nota[]; agenda: EventoAgenda[]; grabaciones: GrabacionExp[];
};
export type MensajeChat = { id: number; fecha: string | null; autor: string | null; texto: string };
export type Chat = {
  documento: { id: string; nombre: string; formato: string; avisos: string[] };
  participantes: { autor: string; mensajes: number }[]; total: number; mensajes: MensajeChat[];
};
export type ResumenSubida = { documentos: { id: string; nuevo: boolean; nombre: string; tipo: string }[]; grabaciones: string[]; para_leer: string[]; avisos: string[] };
export type Conversacion = { id: string; titulo: string; expediente_id: string | null; creada_en: string };
export type TurnoConv = { trabajo_id: string; pregunta: string; estado: Trabajo["estado"]; error: string | null; resultado: Resultado | null; creado_en: string };

export type Bolsa = {
  bolsa: string; total: number; comprometido: number; alertas: number[];
  por_funcion: Record<string, { llamadas: number; costo: number }>;
};

// --- formatos ---
export const fecha = (iso: string | null | undefined) =>
  iso ? new Date(iso.length === 10 ? `${iso}T12:00:00` : `${iso}Z`).toLocaleDateString("es-AR", { day: "numeric", month: "short", year: "numeric" }) : "";
export const fechaHora = (iso: string | null | undefined) =>
  iso ? new Date(`${iso}Z`).toLocaleString("es-AR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
export const usd = (micro: number) => `US$ ${(micro / 1_000_000).toLocaleString("es-AR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const JURISDICCIONES: Record<string, string> = { san_juan: "San Juan", nacional: "Nacional" };
export const nuevaClave = () => crypto.randomUUID();
