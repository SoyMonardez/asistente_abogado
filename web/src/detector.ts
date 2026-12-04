/** Los tiempos son milisegundos del reloj monotónico del navegador. */
export class Detector {
  private inicio?: number;
  private ultima = 0;
  private hablando = false;
  /** Silencio que cierra el turno. Lo ajusta la sesión según cómo termina la frase reconocida. */
  espera = 700;

  reiniciar() {
    this.inicio = undefined;
    this.hablando = false;
  }

  medir(nivel: number, ahora: number, leyendo = false) {
    if (nivel >= (leyendo ? .04 : .014)) {
      this.inicio ??= ahora;
      this.ultima = ahora;
      if (!this.hablando && ahora - this.inicio >= 120) {
        this.hablando = true;
        return "inicio";
      }
    } else if (!this.hablando && ahora - this.ultima > 60) {
      this.reiniciar();
    }
    if (this.hablando && ahora - this.ultima >= this.espera) {
      this.reiniciar();
      return "fin";
    }
  }
}
