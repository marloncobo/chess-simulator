import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

try:
    from control_msgs.action import GripperCommand  # noqa: F401
except ImportError:
    ROS = False
else:
    ROS = True
    carpeta = Path(__file__).resolve().parents[1]/'brazo_kinova'
    sys.path.insert(0, str(carpeta))
    try:
        spec = importlib.util.spec_from_file_location('agarre', carpeta/'agarre.py')
        agarre = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agarre)
    finally:
        sys.path.pop(0)


@unittest.skipUnless(ROS, 'Requiere ROS Humble')
class SecuenciaTest(unittest.TestCase):
    def setUp(self):
        self.escena = agarre.cargar_config(agarre.ESCENA)
        self.base = agarre.cargar_base()
        self.datos = agarre.cargar_agarre()

    def pasos(self, origen='c3', destino='f5'):
        return agarre.secuencia(origen, destino, self.escena, self.base, self.datos)

    def test_orden_a_h_y_tipos(self):
        pasos = self.pasos()
        self.assertEqual([p[0] for p in pasos], list('aabcdefghh'))
        self.assertEqual([p[2] for p in pasos], ['preparar', 'pinza', 'mover', 'pinza', 'mover',
                                                 'mover', 'mover', 'pinza', 'mover', 'mover'])
        self.assertEqual([p[3] for p in pasos if p[2] == 'pinza'], ['abrir', 'cerrar', 'abrir'])

    def test_alturas_y_casillas(self):
        pasos = self.pasos()
        z = self.escena['superficie_z_m']
        origen = agarre.casilla_a_base('c3', self.base, self.escena['ancho_tablero_m'], self.escena['alto_tablero_m'])
        self.assertAlmostEqual(pasos[0][3][2], z + .23)
        self.assertAlmostEqual(pasos[2][3][2], z + .18)
        self.assertAlmostEqual(pasos[6][3][2], z + .18)
        # Bajar y subir es vertical: misma x, y que la casilla.
        for i in (0, 2, 4):
            self.assertAlmostEqual(pasos[i][3][0], origen[0])
            self.assertAlmostEqual(pasos[i][3][1], origen[1])
        self.assertEqual(pasos[-1][3], (.25, 0.0, .30))

    def test_rechaza_casilla_de_la_pieza_virtual_y_repetida(self):
        pieza = self.escena['casilla_pieza']
        for origen, destino in ((pieza, 'f5'), ('c3', pieza), ('c3', 'c3'), ('z9', 'f5')):
            with self.subTest(origen=origen, destino=destino), self.assertRaises(ValueError):
                self.pasos(origen, destino)

    def test_rechaza_agarre_json_invalido(self):
        for cambio in ({'pinza_cerrada': 1.2}, {'pinza_abierta': -.1}, {'agarre_m': float('nan')},
                       {'aproximacion_m': .18}, {'fuerza_cerrar': 0}):
            with self.subTest(cambio=cambio), tempfile.TemporaryDirectory() as carpeta:
                archivo = Path(carpeta)/'agarre.json'
                archivo.write_text(json.dumps({**self.datos, **cambio}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    agarre.cargar_agarre(archivo)


if __name__ == '__main__':
    unittest.main()
