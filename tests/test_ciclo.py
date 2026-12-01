import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from chess_simulator.coordenadas_tablero import TableroFisico

try:
    from control_msgs.action import GripperCommand  # noqa: F401
except ImportError:
    ROS = False
else:
    ROS = True
    carpeta = Path(__file__).resolve().parents[1]/'brazo_kinova'
    sys.path.insert(0, str(carpeta))
    try:
        spec = importlib.util.spec_from_file_location('ciclo', carpeta/'ciclo.py')
        ciclo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ciclo)
    finally:
        sys.path.pop(0)

ANCHO, ALTO = .40, .3975
# Centro de c3 según TableroFisico(.40, .3975): (2.5·.05, 5.5·.0496875).
C3 = {'tipo': 'C', 'color': 'BLANCA', 'casilla': 'c3', 'x_m': .125, 'y_m': .27328125}
PINZA_OK = SimpleNamespace(position=.55, reached_goal=True, stalled=False)


@unittest.skipUnless(ROS, 'Requiere ROS Humble')
class CicloTest(unittest.TestCase):
    def leer(self, datos):
        with tempfile.TemporaryDirectory() as carpeta:
            archivo = Path(carpeta)/'deteccion.json'
            archivo.write_text(json.dumps(datos), encoding='utf-8')
            return ciclo.leer_deteccion(archivo)

    def silencio(self, funcion, *args, **kwargs):
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            resultado = funcion(*args, **kwargs)
        return resultado, salida.getvalue()

    def test_ejemplo_es_coherente_con_coordenadas_tablero(self):
        piezas = ciclo.leer_deteccion(ciclo.ESCENA.with_name('deteccion_ejemplo.json'))
        self.assertEqual(piezas, [C3])
        x, y = TableroFisico('real', ANCHO, ALTO).centro('c3')
        self.assertAlmostEqual(piezas[0]['x_m'], x)
        self.assertAlmostEqual(piezas[0]['y_m'], y)

    def test_json_invalido(self):
        sin_y = {k: v for k, v in C3.items() if k != 'y_m'}
        casos = {
            'no es lista': {'piezas': [C3]},
            'falta campo': [sin_y],
            'casilla inválida': [{**C3, 'casilla': 'i9'}],
            'fuera del tablero': [{**C3, 'x_m': .41}],
            'negativo': [{**C3, 'y_m': -.01}],
            'nan': [{**C3, 'x_m': float('nan')}],
            'punto en otra casilla': [{**C3, 'x_m': .16}],
            'tipo': [{**C3, 'tipo': 'X'}],
            'color': [{**C3, 'color': 'ROJA'}],
            'dos en la misma casilla': [C3, {**C3, 'tipo': 'P'}],
        }
        for nombre, datos in casos.items():
            with self.subTest(nombre), self.assertRaises(ValueError):
                self.leer(datos)

    def test_punto_en_otra_casilla_explica_y_no_usa_el_centro(self):
        with self.assertRaisesRegex(ValueError, r'cae en d3, no en c3.*no se usa el centro'):
            self.leer([{**C3, 'x_m': .16}])

    def test_plan_c3_a_f5_agarra_en_el_punto_detectado(self):
        pieza = {**C3, 'x_m': .13, 'y_m': .26}        # dentro de c3, fuera del centro
        plan = ciclo.planificar(self.leer([pieza]), 'c3', 'f5')
        self.assertEqual([p[0] for p in plan.pasos], list('aabcdefghh'))
        base = ciclo.cargar_base()
        esperado = ciclo.agarre.de_camara_a_base(.13, .26, base, ANCHO, ALTO, .18)
        for o, e in zip(plan.pasos[2][3], esperado):          # b) bajar a agarrar
            self.assertAlmostEqual(o, e)
        destino = ciclo.agarre.casilla_a_base('f5', base, ANCHO, ALTO, .18)
        for o, e in zip(plan.pasos[6][3], destino):           # f) bajar a colocar
            self.assertAlmostEqual(o, e)
        self.assertEqual(plan.avisos, [])

    def test_rechaza_destino_ocupado_y_casillas_invalidas(self):
        deteccion = self.leer([C3, {'tipo': 'P', 'color': 'NEGRA', 'casilla': 'f5',
                                    'x_m': .275, 'y_m': .1739}])
        with self.assertRaisesRegex(ValueError, 'f5 está ocupada'):
            ciclo.planificar(deteccion, 'c3', 'f5')
        for origen, destino in (('e2', 'f6'), ('c3', 'i9'), ('c0', 'f6'), ('c3', 'c3')):
            with self.subTest(origen=origen, destino=destino), self.assertRaises(ValueError):
                ciclo.planificar(deteccion, origen, destino)

    def test_pieza_dudosa_lleva_aviso_visible(self):
        plan = ciclo.planificar(self.leer([{**C3, 'color': 'DUDOSA'}]), 'c3', 'f5')
        self.assertEqual(len(plan.avisos), 1)
        _, salida = self.silencio(ciclo.ejecutar, plan)
        self.assertIn('⚠ AVISO', salida)
        self.assertIn('DUDOSA', salida)

    def test_sin_confirmar_no_mueve_el_brazo(self):
        plan = ciclo.planificar(self.leer([C3]), 'c3', 'f5')
        brazo, pinza = Mock(), Mock()
        with patch.object(ciclo.agarre, 'mover') as mover, patch.object(ciclo.agarre, 'mover_pinza') as mover_pinza:
            for confirmar in (False, None, 'si', 1):
                with self.subTest(confirmar=confirmar):
                    hecho, salida = self.silencio(ciclo.ejecutar, plan, confirmar, brazo, pinza)
                    self.assertFalse(hecho)
                    self.assertIn('el brazo no se mueve', salida)
            hecho, _ = self.silencio(ciclo.ejecutar, plan)
            self.assertFalse(hecho)
        mover.assert_not_called()
        mover_pinza.assert_not_called()
        self.assertEqual(brazo.mock_calls, [])
        self.assertEqual(pinza.mock_calls, [])

    def test_confirmado_ejecuta_en_orden_y_se_detiene_en_el_primer_fallo(self):
        plan = ciclo.planificar(self.leer([C3]), 'c3', 'f5')
        brazo, pinza = Mock(), Mock()
        with patch.object(ciclo.agarre, 'mover') as mover, \
                patch.object(ciclo.agarre, 'mover_pinza', return_value=PINZA_OK) as mover_pinza:
            hecho, _ = self.silencio(ciclo.ejecutar, plan, True, brazo, pinza)
            self.assertTrue(hecho)
            self.assertEqual(mover.call_count, 7)
            self.assertEqual(mover_pinza.call_count, 3)
            self.assertTrue(mover.call_args_list[0].kwargs['preparar'])
        with patch.object(ciclo.agarre, 'mover', side_effect=[None, RuntimeError('sin ruta')]) as mover, \
                patch.object(ciclo.agarre, 'mover_pinza', return_value=PINZA_OK) as mover_pinza:
            with self.assertRaises(ciclo.agarre.PasoFallido) as fallo:
                self.silencio(ciclo.ejecutar, plan, True, brazo, pinza)
            self.assertEqual(fallo.exception.letra, 'b')
            self.assertEqual(mover.call_count, 2)
            self.assertEqual(mover_pinza.call_count, 1)

    def test_casilla_de_punto(self):
        casilla = ciclo.agarre.casilla_de_punto
        self.assertEqual(casilla(0, 0, ANCHO, ALTO), 'a8')
        self.assertEqual(casilla(ANCHO, ALTO, ANCHO, ALTO), 'h1')
        self.assertEqual(casilla(.05, 0, ANCHO, ALTO), 'b8')     # borde interior: casilla siguiente
        self.assertEqual(casilla(.125, .27328125, ANCHO, ALTO), 'c3')


if __name__ == '__main__':
    unittest.main()
