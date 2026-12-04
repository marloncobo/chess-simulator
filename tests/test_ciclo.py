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

# Planificar no necesita ROS: los módulos de ROS se importan solo al mover.
carpeta = Path(__file__).resolve().parents[1]/'brazo_kinova'
sys.path.insert(0, str(carpeta))
try:
    spec = importlib.util.spec_from_file_location('ciclo', carpeta/'ciclo.py')
    ciclo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ciclo)
finally:
    sys.path.pop(0)

E4 = {'tipo': 'P', 'color': 'BLANCA', 'casilla': 'e4'}
PINZA_OK = SimpleNamespace(position=.55, reached_goal=True, stalled=False)


class CicloTest(unittest.TestCase):
    def leer(self, datos):
        with tempfile.TemporaryDirectory() as directorio:
            archivo = Path(directorio)/'deteccion.json'
            archivo.write_text(json.dumps(datos), encoding='utf-8')
            return ciclo.leer_deteccion(archivo)

    def silencio(self, funcion, *args, **kwargs):
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            resultado = funcion(*args, **kwargs)
        return resultado, salida.getvalue()

    def test_ejemplo_de_dos_camaras(self):
        deteccion = ciclo.leer_deteccion(ciclo.ESCENA.with_name('deteccion_ejemplo.json'))
        self.assertEqual(deteccion.piezas, [E4, {'tipo': 'C', 'color': 'NEGRA', 'casilla': 'c6'}])
        self.assertEqual(deteccion.dudosas, frozenset())

    def test_acepta_la_lista_de_una_camara_e_ignora_x_m(self):
        deteccion = self.leer([{**E4, 'x_m': .2, 'y_m': .2}])
        self.assertEqual(deteccion.piezas, [E4])

    def test_json_invalido(self):
        casos = {
            'no es lista': {'otra': [E4]},
            'falta campo': [{'tipo': 'P', 'casilla': 'e4'}],
            'casilla inválida': [{**E4, 'casilla': 'i9'}],
            'tipo': [{**E4, 'tipo': 'X'}],
            'color': [{**E4, 'color': 'ROJA'}],
            'dos en la misma casilla': [E4, {**E4, 'tipo': 'C'}],
            'dudosa inválida': {'piezas': [E4], 'dudosas': ['z0']},
            'dudosas no es lista': {'piezas': [E4], 'dudosas': 'e5'},
        }
        for nombre, datos in casos.items():
            with self.subTest(nombre), self.assertRaises(ValueError):
                self.leer(datos)

    def test_plan_e4_a_e5_va_al_centro_de_las_casillas(self):
        plan = ciclo.planificar(self.leer({'piezas': [E4]}), 'e4', 'e5')
        self.assertEqual([p[0] for p in plan.pasos], list('aabcdefghh'))
        for o, e in zip(plan.pasos[2][3], (.35, .025, .13)):      # b) bajar a agarrar
            self.assertAlmostEqual(o, e)
        for o, e in zip(plan.pasos[6][3], (.30, .025, .13)):      # f) bajar a colocar
            self.assertAlmostEqual(o, e)
        self.assertEqual(plan.avisos, [])
        _, salida = self.silencio(ciclo.imprimir_plan, plan)
        self.assertIn('centro de e4: X=0.350 Z=+0.025', salida)

    def test_rechaza_origen_o_destino_dudosos(self):
        for dudosa in ('e4', 'e5'):
            deteccion = self.leer({'piezas': [E4], 'dudosas': [dudosa]})
            with self.subTest(dudosa=dudosa), self.assertRaisesRegex(ValueError, f'no está segura.*{dudosa}'):
                ciclo.planificar(deteccion, 'e4', 'e5')
        # Una dudosa en otra casilla no impide el movimiento.
        ciclo.planificar(self.leer({'piezas': [E4], 'dudosas': ['a1']}), 'e4', 'e5')

    def test_rechaza_destino_ocupado_y_casillas_invalidas(self):
        deteccion = self.leer([E4, {'tipo': 'P', 'color': 'NEGRA', 'casilla': 'f5'}])
        with self.assertRaisesRegex(ValueError, 'f5 está ocupada'):
            ciclo.planificar(deteccion, 'e4', 'f5')
        for origen, destino in (('e2', 'f6'), ('e4', 'i9'), ('c0', 'f6'), ('e4', 'e4')):
            with self.subTest(origen=origen, destino=destino), self.assertRaises(ValueError):
                ciclo.planificar(deteccion, origen, destino)

    def test_pieza_dudosa_lleva_aviso_visible(self):
        plan = ciclo.planificar(self.leer([{**E4, 'color': 'DUDOSA'}]), 'e4', 'e5')
        self.assertEqual(len(plan.avisos), 1)
        _, salida = self.silencio(ciclo.ejecutar, plan)
        self.assertIn('⚠ AVISO', salida)
        self.assertIn('DUDOSA', salida)

    def test_sin_confirmar_no_mueve_el_brazo(self):
        plan = ciclo.planificar(self.leer([E4]), 'e4', 'e5')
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
        plan = ciclo.planificar(self.leer([E4]), 'e4', 'e5')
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


if __name__ == '__main__':
    unittest.main()
