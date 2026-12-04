import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from chess_simulator.coordenadas_tablero import TableroFisico
from chess_simulator.exportar_deteccion import (ExportadorDeteccion, ExportadorPosicion,
                                                deteccion_de_posicion, guardar_atomico,
                                                piezas_para_brazo, traducir)
from chess_simulator.seguimiento import Observacion
from chess_simulator.vision_vivo import construir_observacion

# 800 px por lado: cada casilla mide 100 px y el punto (250, 550) es el centro de c3.
ESQUINAS = [(0, 0), (800, 0), (800, 800), (0, 800)]
TABLERO = TableroFisico("real", .40, .3975)
FONDO = np.random.default_rng(1).integers(0, 255, (800, 800, 3), dtype=np.uint8)

# ciclo.py se carga sin ROS: solo se usa validar_deteccion; no se conecta el brazo.
carpeta = Path(__file__).resolve().parents[1]/"brazo_kinova"
sys.path.insert(0, str(carpeta))
try:
    spec = importlib.util.spec_from_file_location("ciclo", carpeta/"ciclo.py")
    ciclo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ciclo)
finally:
    sys.path.pop(0)


def deteccion(x, y, pieza="C", color="BLANCA", conf=.9):
    return {"pieza": pieza, "color": color, "conf": conf, "punto": (x, y), "base": None}


def movido(i):
    return np.roll(FONDO, 40 * i, axis=1)


class ExportarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ruta = Path(self.tmp.name)/"deteccion.json"

    def assertPiezas(self, obtenidas, esperadas):
        # OpenCV proyecta en float32: los metros coinciden a menos de 1 µm.
        self.assertEqual(len(obtenidas), len(esperadas))
        for o, e in zip(obtenidas, esperadas):
            self.assertEqual({k: o[k] for k in ("tipo", "color", "casilla")},
                             {k: e[k] for k in ("tipo", "color", "casilla")})
            self.assertAlmostEqual(o["x_m"], e["x_m"], places=6)
            self.assertAlmostEqual(o["y_m"], e["y_m"], places=6)

    def enviar(self, exportador, secuencia, frame, detecciones):
        salida = {"frame": frame, "secuencia": secuencia, "detecciones": detecciones}
        apoyos = {}
        obs, _, _, razones = construir_observacion(detecciones, ESQUINAS, secuencia, apoyos)
        return exportador.procesar(salida, ESQUINAS, obs, apoyos, razones)

    def test_cuadro_que_se_estabiliza_genera_json_con_formato(self):
        exportador = ExportadorDeteccion(self.ruta, TABLERO, umbral=4.0, frames_minimos=3)
        piezas = [deteccion(250, 550), deteccion(530, 120, "P", "NEGRA")]   # c3 y f7
        secuencia = 0
        for i in range(1, 5):                   # escena en movimiento
            secuencia += 1
            guardado, _ = self.enviar(exportador, secuencia, movido(i), piezas)
            self.assertFalse(guardado)
        # Tres cambios quietos = cuatro cuadros quietos: el primero se compara
        # con el último cuadro en movimiento.
        for i in range(4):
            secuencia += 1
            guardado, mensaje = self.enviar(exportador, secuencia, FONDO, piezas)
            self.assertEqual(guardado, i == 3)
            if i < 3:
                self.assertFalse(self.ruta.exists())
        self.assertIn(f"cuadro {secuencia}", mensaje)
        datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        self.assertPiezas(datos, [
            {"tipo": "C", "color": "BLANCA", "casilla": "c3", "x_m": .125, "y_m": .27328125},
            {"tipo": "P", "color": "NEGRA", "casilla": "f7", **dict(zip(("x_m", "y_m"), TABLERO.a_metros(5.3, 1.2)))},
        ])
        for pieza in datos:
            self.assertEqual(set(pieza), {"tipo", "color", "casilla", "x_m", "y_m"})
            self.assertIn(pieza["tipo"], "TCADRP")
            self.assertIn(pieza["color"], ("BLANCA", "NEGRA", "DUDOSA"))
        self.assertEqual(ciclo.validar_deteccion(datos).piezas,
                         [{k: p[k] for k in ("tipo", "color", "casilla")} for p in datos])

    def test_una_vez_por_escena_quieta_y_otra_tras_moverse(self):
        exportador = ExportadorDeteccion(self.ruta, TABLERO, umbral=4.0, frames_minimos=2)
        piezas = [deteccion(250, 550)]
        cuadros = [FONDO] * 6 + [movido(1)] + [movido(1)] * 2
        with patch("chess_simulator.exportar_deteccion.guardar_atomico") as guardar:
            resultados = [self.enviar(exportador, i, f, piezas)[0] for i, f in enumerate(cuadros, 1)]
        self.assertEqual(resultados, [False, False, True, False, False, False, False, False, True])
        self.assertEqual(guardar.call_count, 2)

    def test_json_a_medio_escribir_no_queda_visible(self):
        guardar_atomico(self.ruta, [{"tipo": "T"}])
        anterior = self.ruta.read_text(encoding="utf-8")

        def a_medias(datos, archivo, **_):
            archivo.write('[{"tipo": "C", "col')
            raise OSError("disco lleno")
        with patch("chess_simulator.exportar_deteccion.json.dump", side_effect=a_medias):
            with self.assertRaises(OSError):
                guardar_atomico(self.ruta, [{"tipo": "C"}])
        self.assertEqual(self.ruta.read_text(encoding="utf-8"), anterior)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ["deteccion.json"])

        vistos = []
        reemplazar = __import__("os").replace

        def espiar(origen, destino):
            # Justo antes de renombrar, el destino aún tiene la versión anterior completa.
            vistos.append((Path(destino).read_text(encoding="utf-8"), json.loads(Path(origen).read_text())))
            reemplazar(origen, destino)
        with patch("chess_simulator.exportar_deteccion.os.replace", side_effect=espiar):
            guardar_atomico(self.ruta, [{"tipo": "C"}])
        self.assertEqual(vistos, [(anterior, [{"tipo": "C"}])])
        self.assertEqual(json.loads(self.ruta.read_text(encoding="utf-8")), [{"tipo": "C"}])

    def test_pieza_fuera_de_su_casilla_no_se_guarda(self):
        obs = Observacion.desde_dict({"secuencia": 1, "completa": True,
                                      "piezas": [{"casilla": "c3", "pieza": "C"}]})
        apoyos = {(5, 2): (3.4, 5.5, .9)}      # declarada c3, apoyo en d3
        piezas, avisos = piezas_para_brazo(obs, apoyos, [], [], ESQUINAS, TABLERO)
        self.assertIsNone(piezas)
        self.assertRegex(avisos[0], r"c3.*cae en d3.*no se usa el centro")

        exportador = ExportadorDeteccion(self.ruta, TABLERO, umbral=4.0, frames_minimos=1)
        salida = {"frame": FONDO, "secuencia": 1, "detecciones": []}
        exportador.procesar(salida, ESQUINAS, obs, apoyos, [])
        salida = {**salida, "secuencia": 2}
        obs2 = Observacion.desde_dict({"secuencia": 2, "completa": True,
                                       "piezas": [{"casilla": "c3", "pieza": "C"}]})
        guardado, mensaje = exportador.procesar(salida, ESQUINAS, obs2, apoyos, [])
        self.assertFalse(guardado)
        self.assertIn("no guardada", mensaje)
        self.assertFalse(self.ruta.exists())

    def test_dudosa_se_guarda_solo_si_el_color_es_el_unico_problema(self):
        exportador = ExportadorDeteccion(self.ruta, TABLERO, umbral=4.0, frames_minimos=1)
        dudosa = [deteccion(260, 540, color="DUDOSA")]
        self.enviar(exportador, 1, FONDO, dudosa)
        guardado, _ = self.enviar(exportador, 2, FONDO, dudosa)
        self.assertTrue(guardado)
        x, y = TABLERO.a_metros(2.6, 5.4)        # apoyo detectado, no el centro de c3
        self.assertPiezas(json.loads(self.ruta.read_text(encoding="utf-8")),
                          [{"tipo": "C", "color": "DUDOSA", "casilla": "c3", "x_m": x, "y_m": y}])

        self.ruta.unlink()
        exportador = ExportadorDeteccion(self.ruta, TABLERO, umbral=4.0, frames_minimos=1)
        debil = [deteccion(260, 540, color="DUDOSA", conf=.3)]   # color dudoso + baja confianza
        self.enviar(exportador, 1, FONDO, debil)
        guardado, mensaje = self.enviar(exportador, 2, FONDO, debil)
        self.assertFalse(guardado)
        self.assertIn("Baja confianza", mensaje)
        self.assertFalse(self.ruta.exists())

    def test_cuadro_estable_distinto_del_analizado_no_se_guarda(self):
        exportador = ExportadorDeteccion(self.ruta, TABLERO, umbral=4.0, frames_minimos=1)
        piezas = [deteccion(250, 550)]
        self.enviar(exportador, 1, FONDO, piezas)
        apoyos = {}
        obs, _, _, razones = construir_observacion(piezas, ESQUINAS, 7, apoyos)   # otra secuencia
        salida = {"frame": FONDO, "secuencia": 2, "detecciones": piezas}
        guardado, mensaje = exportador.procesar(salida, ESQUINAS, obs, apoyos, razones)
        self.assertFalse(guardado)
        self.assertIn("no es el que analizó YOLO", mensaje)
        self.assertFalse(self.ruta.exists())

    def test_traduccion_de_codigos(self):
        self.assertEqual(traducir("C"), ("C", "BLANCA"))
        self.assertEqual(traducir("c"), ("C", "NEGRA"))
        self.assertEqual(traducir("?C"), ("C", "DUDOSA"))
        self.assertEqual(traducir("p"), ("P", "NEGRA"))


def posicion(**piezas):
    """posicion(e4="P", c6="c") → tablero 8×8 como SeguimientoPorCasilla.posicion."""
    tablero = [[""]*8 for _ in range(8)]
    for casilla, codigo in piezas.items():
        tablero[8-int(casilla[1])]["abcdefgh".index(casilla[0])] = codigo
    return tuple(map(tuple, tablero))


class ExportadorPosicionTest(unittest.TestCase):
    """Dos cámaras: se guarda la posición confirmada que muestra el tablero."""

    def seguimiento(self, piezas, dudosas=(), pendientes=None):
        return SimpleNamespace(posicion=piezas, dudosas=frozenset(dudosas), pendientes=pendientes or {})

    def test_formato_que_lee_ciclo(self):
        datos = deteccion_de_posicion(posicion(e4="P", c6="c", a1="?T"), {(2, 3)}, 7)
        self.assertEqual(datos, {"fuente": "dos_camaras", "secuencia": 7, "dudosas": ["d6"], "piezas": [
            {"tipo": "T", "color": "DUDOSA", "casilla": "a1"},
            {"tipo": "C", "color": "NEGRA", "casilla": "c6"},
            {"tipo": "P", "color": "BLANCA", "casilla": "e4"}]})
        leida = ciclo.validar_deteccion(json.loads(json.dumps(datos)))
        self.assertEqual(leida.dudosas, frozenset({"d6"}))
        plan = ciclo.planificar(leida, "e4", "e5")
        self.assertEqual(plan.pieza["casilla"], "e4")

    def test_guarda_solo_lo_confirmado_y_cuando_cambia(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio)/"deteccion.json"
            exportador = ExportadorPosicion(ruta)
            self.assertIsNone(exportador.procesar(self.seguimiento(None), 1))
            self.assertFalse(ruta.exists())
            # Cambio pendiente de confirmar: la escena aún no está quieta.
            self.assertIsNone(exportador.procesar(self.seguimiento(posicion(e4="P"), pendientes={(4, 4): 1}), 2))
            self.assertFalse(ruta.exists())
            aviso = exportador.procesar(self.seguimiento(posicion(e4="P")), 3)
            self.assertIn("P blanca e4", aviso)
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["secuencia"], 3)
            # Igual que antes: no se reescribe.
            self.assertIsNone(exportador.procesar(self.seguimiento(posicion(e4="P")), 4))
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["secuencia"], 3)
            # Solo cambian las dudosas: se guarda sin avisar.
            self.assertIsNone(exportador.procesar(self.seguimiento(posicion(e4="P"), {(0, 0)}), 5))
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["dudosas"], ["a8"])
            aviso = exportador.procesar(self.seguimiento(posicion(e5="P")), 6)
            self.assertIn("e5", aviso)
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["piezas"][0]["casilla"], "e5")


if __name__ == "__main__":
    unittest.main()
