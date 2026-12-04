import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

# Planificar no necesita ROS: los módulos de ROS se importan solo al mover.
carpeta = Path(__file__).resolve().parents[1]/'brazo_kinova'
sys.path.insert(0, str(carpeta))
try:
    spec = importlib.util.spec_from_file_location('agarre', carpeta/'agarre.py')
    agarre = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agarre)
finally:
    sys.path.pop(0)


class SecuenciaTest(unittest.TestCase):
    def setUp(self):
        self.escena = agarre.cargar_config(agarre.ESCENA)
        self.base = agarre.cargar_base()
        self.datos = agarre.cargar_agarre()

    def pasos(self, origen='e4', destino='e5'):
        return agarre.secuencia(origen, destino, self.escena, self.base, self.datos)

    def test_orden_a_h_y_tipos(self):
        pasos = self.pasos()
        self.assertEqual([p[0] for p in pasos], list('aabcdefghh'))
        self.assertEqual([p[2] for p in pasos], ['preparar', 'pinza', 'mover', 'pinza', 'mover',
                                                 'mover', 'mover', 'pinza', 'mover', 'mover'])
        self.assertEqual([p[3] for p in pasos if p[2] == 'pinza'], ['abrir', 'cerrar', 'abrir'])

    def test_va_al_centro_de_las_casillas_a_las_alturas_medidas(self):
        # base_link = (X, Z, Y) de la GUI. e4: X 0.35, Z 0.025; e5: X 0.30.
        pasos = self.pasos()
        for i in (0, 2, 4):
            self.assertAlmostEqual(pasos[i][3][0], .35)
            self.assertAlmostEqual(pasos[i][3][1], .025)
        for i in (5, 6, 8):
            self.assertAlmostEqual(pasos[i][3][0], .30)
            self.assertAlmostEqual(pasos[i][3][1], .025)
        self.assertAlmostEqual(pasos[2][3][2], .13)       # b) agarre
        self.assertAlmostEqual(pasos[6][3][2], .13)       # f) colocación
        for i in (0, 4, 5, 8):
            self.assertAlmostEqual(pasos[i][3][2], .23)   # aproximación
        self.assertEqual(pasos[-1][3], (.25, 0.0, .30))

    def test_ningun_paso_baja_de_la_altura_minima(self):
        self.assertEqual(agarre.ALTURA_MINIMA_Y, .13)
        for origen, destino in (('e4', 'e5'), ('a8', 'h1'), ('h1', 'a8')):
            for letra, _, tipo, valor in self.pasos(origen, destino):
                if tipo != 'pinza':
                    with self.subTest(origen=origen, paso=letra):
                        self.assertGreaterEqual(valor[2], .13 - 1e-9)

    def test_rechaza_alturas_por_debajo_de_013(self):
        for cambio in ({'agarre_y': .129}, {'colocacion_y': .013}, {'agarre_y': .013, 'colocacion_y': .013},
                       {'posicion_segura_base_m': {'x': .25, 'y': 0., 'z': .1}}):
            with self.subTest(cambio=cambio), tempfile.TemporaryDirectory() as directorio:
                archivo = Path(directorio)/'agarre.json'
                archivo.write_text(json.dumps({**self.datos, **cambio}), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'altura mínima'):
                    agarre.cargar_agarre(archivo)
        # Aunque los datos lleguen sin pasar por cargar_agarre, la secuencia tampoco baja.
        with self.assertRaisesRegex(ValueError, 'altura mínima'):
            agarre.secuencia('e4', 'e5', self.escena, self.base, {**self.datos, 'agarre_y': .05})

    def test_formato_como_la_gui(self):
        self.assertEqual(agarre.formato_punto((.35, .025, .013)), 'X=0.350 Y=0.013 Z=+0.025')

    def test_rechaza_casilla_de_la_pieza_virtual_repetida_o_invalida(self):
        pieza = self.escena['casilla_pieza']
        for origen, destino in ((pieza, 'f5'), ('c3', pieza), ('c3', 'c3'), ('z9', 'f5'), ('c3', 'i1')):
            with self.subTest(origen=origen, destino=destino), self.assertRaises(ValueError):
                self.pasos(origen, destino)

    def test_rechaza_agarre_json_invalido(self):
        for cambio in ({'pinza_cerrada': 1.2}, {'pinza_abierta': -.1}, {'agarre_y': float('nan')},
                       {'aproximacion_y': .13}, {'colocacion_y': .25}, {'agarre_y': 2.0},
                       {'fuerza_cerrar': 0}):
            with self.subTest(cambio=cambio), tempfile.TemporaryDirectory() as directorio:
                archivo = Path(directorio)/'agarre.json'
                archivo.write_text(json.dumps({**self.datos, **cambio}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    agarre.cargar_agarre(archivo)
        sin_clave = {k: v for k, v in self.datos.items() if k != 'agarre_y'}
        with tempfile.TemporaryDirectory() as directorio:
            archivo = Path(directorio)/'agarre.json'
            archivo.write_text(json.dumps(sin_clave), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Falta'):
                agarre.cargar_agarre(archivo)


if __name__ == '__main__':
    unittest.main()
