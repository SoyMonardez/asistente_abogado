import test from "node:test";
import assert from "node:assert/strict";
import { Detector } from "../src/detector.ts";

test("ignora silencio y golpes breves, espera una pausa y termina una sola vez", () => {
  const d = new Detector();
  const eventos = [];
  for (let t = 0; t < 5000; t += 20) {
    const fuerte = t === 100 || (t >= 500 && t < 1000) || (t >= 1500 && t < 2200);
    const evento = d.medir(fuerte ? .06 : .002, t);
    if (evento) eventos.push([evento, t]);
  }
  assert.deepEqual(eventos, [["inicio", 620], ["fin", 2880]]);
});
test("descarta el turno al silenciar y exige más volumen durante la lectura", () => {
  const d = new Detector();
  for (let t = 0; t < 400; t += 20) assert.equal(d.medir(.022, t, true), undefined);
  d.medir(.07, 400, true);
  assert.equal(d.medir(.07, 540, true), "inicio");
  d.reiniciar();
  assert.equal(d.medir(0, 3000), undefined);
});
