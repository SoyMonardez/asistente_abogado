"""Reconocimiento de voz y clasificación de fragmentos locales, sin historial ni red durante la escucha."""
import io
import re
from pathlib import Path


def puntuar(texto: str, parcial: bool = False) -> str:
    """Respetar la transcripción, incluidos negaciones, números, abreviaturas y nombres."""
    t = re.sub(r"\s+([,.;:?!])", r"\1", texto.strip())
    t = re.sub(r"(?<=\S)([¿¡])", r" \1", t)
    t = re.sub(r"([¿¡])\s+", r"\1", t)
    if not t:
        return ""
    # El modelo a veces entrega solo el cierre de pregunta o exclamación.
    t = re.sub(r"(^|[.!?]\s+)([^¿¡.!?]+)([?!])",
               lambda m: m[1] + ("¿" if m[3] == "?" else "¡") + m[2] + m[3], t)
    if not parcial and "¿" not in t:
        t = re.sub(r"^(hola,? )?(me (?:escuch[aá]s|o[ií]s)(?: bien)?|c[oó]mo est[aá]s)[.]?$",
                   lambda m: (m[1] or "") + "¿" + m[2] + "?", t, flags=re.I)
    t = re.sub(r"^([¿¡]?)(\w)", lambda m: m[1] + m[2].upper(), t)
    if not parcial and t[-1].isalnum():
        t += "?" if t.count("¿") > t.count("?") else "!" if t.count("¡") > t.count("!") else "."
    return t


EJEMPLOS = {
    "correccion": ["En realidad me equivoqué, quiero corregir lo que te dije.",
                   "No, perdón, quise decir otra cosa. Te aclaro ese dato.",
                   "Me confundí, no fue el martes sino el jueves."],
    "relato": ["Te cuento lo que pasó con mi cliente, primero me llamó y después vino.",
               "Quiero contarte lo que pasó ayer. Estaba en casa y recibí una carta.",
               "Resulta que me reuní con la familia y después me explicaron la situación."],
    "pregunta": ["¿Me escuchás bien? ¿Cómo estás?", "¿Qué puedo hacer y qué me recomendás?",
                 "¿Es legal esto? ¿Cuánto tiempo tengo para reclamar?"],
    "pedido": ["Necesito que investigues si esto es legal y busques las normas.",
               "Quiero que me ayudes a redactar y ordenar esta información.",
               "Revisá los mensajes y buscá en el expediente."],
    "otro": ["Hola, buenas tardes. Muchas gracias.", "Bueno, a ver, un momento, dejame pensar.",
             "No sé si esto es cierto o si me estoy confundiendo."],
}


def decidir(texto: str, categoria: str, similitud: float, margen: float) -> str | None:
    if len(texto.split()) < 6 or similitud < .53 or margen < .075 or re.search(r"[¿?¡!]", texto):
        return None
    if re.search(r"\b(?:investig\w+|necesito que|es legal|pod[eé]s|busc[aá]|por favor|cu[aá]nto)\b", texto, re.I):
        return None
    return {"correccion": "entiendo", "relato": "ajá"}.get(categoria)


def _modelo(repo: str, revision: str, archivos: list[str]) -> Path:
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError
    args = dict(repo_id=repo, revision=revision, allow_patterns=archivos)
    try:
        return Path(snapshot_download(**args, local_files_only=True))
    except (LocalEntryNotFoundError, FileNotFoundError):
        return Path(snapshot_download(**args))


class Escucha:
    simulado = False

    def __init__(self):
        import onnx_asr
        import onnxruntime as ort
        from tokenizers import Tokenizer
        voz = _modelo("istupakov/parakeet-tdt-0.6b-v3-onnx", "8f23f0c03c8761650bdb5b40aaf3e40d2c15f1ce",
                      ["*.int8.onnx", "config.json", "vocab.txt", "nemo128.onnx"])
        opciones = ort.SessionOptions()
        opciones.intra_op_num_threads = 5
        opciones.inter_op_num_threads = 1
        opciones.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.asr = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", path=voz, quantization="int8",
                                      providers=["CPUExecutionProvider"], sess_options=opciones)
        mini = _modelo("Xenova/paraphrase-multilingual-MiniLM-L12-v2", "2c4055b12046f11709e9df2c122e59ffbdc2f900",
                       ["tokenizer.json", "onnx/model_quantized.onnx"])
        self.tokenizador = Tokenizer.from_file(str(mini / "tokenizer.json"))
        self.tokenizador.enable_truncation(max_length=96)
        self.modelo = ort.InferenceSession(str(mini / "onnx/model_quantized.onnx"), opciones,
                                           providers=["CPUExecutionProvider"])
        self.ejemplos = {k: [self.vector(t) for t in grupo] for k, grupo in EJEMPLOS.items()}

    def vector(self, texto):
        import numpy as np
        ids = np.asarray([self.tokenizador.encode(texto).ids], dtype=np.int64)
        salida = self.modelo.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids),
                                      "token_type_ids": np.zeros_like(ids)})[0]
        vector = salida[0].mean(axis=0)
        return vector / max(float(np.linalg.norm(vector)), 1e-8)

    def interpretar(self, texto: str):
        if len(texto.split()) < 6:
            return None
        v = self.vector(texto)
        orden = sorted(((max(float(v @ e) for e in ejemplos), k) for k, ejemplos in self.ejemplos.items()), reverse=True)
        mejor, categoria = orden[0]
        return decidir(texto, categoria, mejor, mejor - orden[1][0])

    def reconocer(self, audio: bytes, parcial: bool) -> dict:
        from faster_whisper.audio import decode_audio
        import numpy as np
        muestras = decode_audio(io.BytesIO(audio), sampling_rate=16000)
        if len(muestras) < 3200 or np.max(np.abs(muestras)) < .012:
            return {"texto": "", "simulado": False, "aviso": None}
        # El modo conversación manda ventanas breves. El dictado manual puede ser largo.
        if len(muestras) > 16000 * 185:
            raise ValueError("Audio demasiado largo")
        partes = []
        while len(muestras) > 16000 * 25:
            tramo = muestras[16000*20:16000*25].reshape(-1, 800)
            corte = 16000*20 + int(np.argmin(np.mean(tramo**2, axis=1))) * 800 + 400
            partes.append(self.asr.recognize(muestras[:corte], sample_rate=16000))
            muestras = muestras[corte:]
        partes.append(self.asr.recognize(muestras, sample_rate=16000))
        texto = puntuar(" ".join(partes), parcial)
        return {"texto": texto, "simulado": False, "aviso": self.interpretar(texto) if parcial else None}
