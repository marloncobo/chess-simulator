#!/usr/bin/env python3
"""Tablero y pieza provisional: geometría de colisión en MoveIt y marcas en RViz.

Las mallas son visuales. Cuando hay una colisión de pieza, se aproxima con un cilindro.
No envía órdenes al brazo ni a la pinza. Requiere move_group iniciado.
Leer la configuración y calcular casillas no necesita ROS.
"""
import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

from brazo_kinova.control.conversion import cargar_base, casilla_a_gui, indices
from brazo_kinova.rutas import CONFIG as DIRECTORIO_CONFIG

FRAME = 'base_link'
TABLERO = 'semillero_tablero_virtual'
PIEZA = 'semillero_pieza_virtual'
CONFIG = DIRECTORIO_CONFIG / 'escena_virtual.json'
MODELOS = Path(__file__).with_name('modelos')
PIEZAS = {
    'Rey': ('rey', 1.00),
    'Dama': ('dama', 0.94),
    'Torre': ('torre', 0.78),
    'Alfil': ('alfil', 0.89),
    'Caballo': ('caballo', 0.84),
    'Peón': ('peon', 0.72),
}
COLORES = {'Blanca': (0.96, 0.91, 0.79), 'Negra': (0.22, 0.25, 0.32)}

# Las casillas salen de conversion.py y base_tablero.json (la referencia medida):
# la fila 8 es la más próxima a la base y las filas 8→1 avanzan en +X de
# base_link; las columnas a→h avanzan en +Y. centro_x_m y centro_y_m se
# calculan de la referencia; ancho_tablero_m (a→h, eje Y) y alto_tablero_m
# (8→1, eje X) valen 8 casillas. evaluar_alcance.py puede sobrescribirlos
# para comparar otras ubicaciones.


def cargar_config(ruta, base=None):
    config = json.loads(Path(ruta).read_text(encoding='utf-8'))
    base = base or cargar_base()
    a8, h1 = casilla_a_gui('a8', base), casilla_a_gui('h1', base)
    lado = 8*base['lado_casilla_m']
    config.setdefault('ancho_tablero_m', lado)
    config.setdefault('alto_tablero_m', lado)
    # Centro del tablero en base_link: X de la GUI → x, Z de la GUI → y.
    config.setdefault('centro_x_m', (a8[0] + h1[0])/2)
    config.setdefault('centro_y_m', (a8[1] + h1[1])/2)
    for clave in ('ancho_tablero_m', 'alto_tablero_m', 'centro_x_m', 'centro_y_m', 'superficie_z_m',
                  'grosor_tablero_m', 'altura_pieza_m', 'diametro_pieza_m'):
        valor = config[clave]
        if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
            raise ValueError(f'{clave} debe ser un número finito en metros.')
    for clave in ('ancho_tablero_m', 'alto_tablero_m', 'grosor_tablero_m', 'altura_pieza_m', 'diametro_pieza_m'):
        if config[clave] <= 0:
            raise ValueError(f'{clave} debe ser mayor que cero.')
    if config['diametro_pieza_m'] >= min(config['ancho_tablero_m'], config['alto_tablero_m'])/8:
        raise ValueError('La pieza debe ser más estrecha que una casilla.')
    config.setdefault('tipo_pieza', 'Rey')
    config.setdefault('color_pieza', 'Blanca')
    piezas_iniciales(config)
    if 'piezas_editables' in config:
        piezas_iniciales(config, editable=True)
    return config


@dataclass(frozen=True)
class Pieza:
    id: int
    tipo: str
    color: str

    @property
    def objeto_id(self):
        return PIEZA if self.id == 100 else f'{PIEZA}_{self.id}'


def piezas_iniciales(config, *, editable=False):
    """Devuelve piezas por casilla, incluida la configuración antigua de una sola pieza."""
    if editable and 'piezas_editables' in config:
        datos = config['piezas_editables']
    elif 'piezas' in config:
        datos = config['piezas']
    elif 'piezas_editables' in config and 'casilla_pieza' not in config:
        datos = config['piezas_editables']
    else:
        datos = [{'casilla': config.get('casilla_pieza'), 'tipo': config['tipo_pieza'],
                  'color': config['color_pieza']}]
    if not isinstance(datos, list):
        raise ValueError('piezas debe ser una lista.')
    piezas = {}
    for id_pieza, pieza in enumerate(datos, start=100):
        if not isinstance(pieza, dict):
            raise ValueError('Cada pieza debe tener casilla, tipo y color.')
        casilla, tipo, color = (pieza.get(clave) for clave in ('casilla', 'tipo', 'color'))
        indices(casilla)
        if casilla in piezas:
            raise ValueError(f'Hay dos piezas en {casilla}.')
        if not isinstance(tipo, str) or tipo not in PIEZAS:
            raise ValueError(f'Tipo de pieza inválido en {casilla}: {tipo!r}.')
        if not isinstance(color, str) or color not in COLORES:
            raise ValueError(f'Color de pieza inválido en {casilla}: {color!r}.')
        piezas[casilla] = Pieza(id_pieza, tipo, color)
    return piezas


def pasos(config):
    """(paso_x, paso_y): filas 8→1 recorren el alto en X; columnas a→h el ancho en Y."""
    return config['alto_tablero_m']/8, config['ancho_tablero_m']/8


def centro_casilla(config, casilla):
    """Filas 8→1 avanzan en +X; columnas a→h avanzan en +Y de la base."""
    paso_x, paso_y = pasos(config)
    return (config['centro_x_m'] + (4.5-int(casilla[1]))*paso_x,
            config['centro_y_m'] + ('abcdefgh'.index(casilla[0])-3.5)*paso_y)


def pose(x, y, z):
    from geometry_msgs.msg import Pose
    p = Pose()
    p.position.x, p.position.y, p.position.z = float(x), float(y), float(z)
    p.orientation.w = 1.0
    return p


def objetos(config, incluir_pieza=True):
    from moveit_msgs.msg import CollisionObject
    from shape_msgs.msg import SolidPrimitive
    tablero = CollisionObject()
    tablero.id, tablero.header.frame_id = TABLERO, FRAME
    caja = SolidPrimitive()
    caja.type = SolidPrimitive.BOX
    caja.dimensions = [float(config['alto_tablero_m']), float(config['ancho_tablero_m']),
                       float(config['grosor_tablero_m'])]
    tablero.primitives = [caja]
    tablero.primitive_poses = [pose(config['centro_x_m'], config['centro_y_m'],
                                     config['superficie_z_m']-config['grosor_tablero_m']/2)]
    tablero.operation = CollisionObject.ADD
    if not incluir_pieza:
        return [tablero]

    return [tablero, *(objeto_pieza(config, pieza, casilla=casilla)
                       for casilla, pieza in piezas_iniciales(config).items())]


def objeto_pieza(config, pieza, *, casilla=None, efector=None, altura_agarre=None):
    from moveit_msgs.msg import CollisionObject
    from shape_msgs.msg import SolidPrimitive

    marca = marca_pieza(config, casilla=casilla, altura_agarre=altura_agarre,
                        efector=efector, tipo=pieza.tipo, color=pieza.color, id_pieza=pieza.id)
    objeto = CollisionObject()
    objeto.id, objeto.header.frame_id = pieza.objeto_id, marca.header.frame_id
    cilindro = SolidPrimitive()
    cilindro.type = SolidPrimitive.CYLINDER
    # Dos milímetros de holgura por extremo al agarrar o apoyar la pieza.
    altura = marca.scale.z - min(.004, marca.scale.z/10) if efector else marca.scale.z
    cilindro.dimensions = [altura, marca.scale.x/2]
    objeto.primitives = [cilindro]
    objeto.primitive_poses = [marca.pose]
    objeto.operation = CollisionObject.ADD
    return objeto


def marcas(config, incluir_pieza=True):
    from visualization_msgs.msg import Marker, MarkerArray
    resultado = MarkerArray()

    def agregar(tipo, posicion, escala, color):
        m = Marker()
        m.header.frame_id = FRAME
        m.ns, m.id, m.type = 'semillero_escena', len(resultado.markers), tipo
        m.action, m.pose = Marker.ADD, posicion
        m.scale.x, m.scale.y, m.scale.z = escala
        m.color.r, m.color.g, m.color.b, m.color.a = color
        resultado.markers.append(m)
        return m

    paso_x, paso_y = pasos(config)
    z = config['superficie_z_m']
    for fila in range(8):
        for columna in range(8):
            casilla = f"{'abcdefgh'[columna]}{fila+1}"
            x, y = centro_casilla(config, casilla)
            color = (0.83, 0.74, 0.58, 1.0) if (fila+columna)%2 else (0.22, 0.14, 0.09, 1.0)
            agregar(Marker.CUBE, pose(x, y, z-config['grosor_tablero_m']/2),
                    (paso_x, paso_y, float(config['grosor_tablero_m'])), color)
    if incluir_pieza:
        for casilla, pieza in piezas_iniciales(config).items():
            resultado.markers.append(marca_pieza(config, casilla=casilla, tipo=pieza.tipo,
                                                 color=pieza.color, id_pieza=pieza.id))
    for casilla in ('a1', 'h1', 'a8', 'h8'):
        x, y = centro_casilla(config, casilla)
        m = agregar(Marker.TEXT_VIEW_FACING, pose(x, y, z+0.006),
                    (0.0, 0.0, 0.018), (0.2, 0.7, 1.0, 1.0))
        m.text = casilla
    return resultado


def marca_pieza(config, *, casilla=None, altura_agarre=None, efector=None, tipo=None, color=None, id_pieza=100):
    from visualization_msgs.msg import Marker

    m = Marker()
    m.ns, m.id = 'semillero_pieza', id_pieza
    m.type, m.action = Marker.MESH_RESOURCE, Marker.ADD
    archivo, escala_altura = PIEZAS[tipo or config['tipo_pieza']]
    m.mesh_resource = (MODELOS / f"{archivo}.stl").resolve().as_uri()
    altura = float(config['altura_pieza_m']) * escala_altura
    superficie = config['superficie_z_m']
    if efector is None:
        x, y = centro_casilla(config, casilla)
        m.header.frame_id = FRAME
        m.pose = pose(x, y, superficie + altura/2)
    else:
        m.header.frame_id = efector
        m.frame_locked = True
        # Con la pinza hacia abajo, el eje Z del efector apunta al tablero.
        m.pose = pose(0, 0, altura_agarre - superficie - altura/2)
        # Compensa la orientación invertida del efector para mantener la pieza vertical.
        m.pose.orientation.x, m.pose.orientation.w = 1.0, 0.0
    m.scale.x = m.scale.y = float(config['diametro_pieza_m'])
    m.scale.z = altura
    m.color.r, m.color.g, m.color.b = COLORES[color or config['color_pieza']]
    m.color.a = 1.0
    return m


def crear_nodo(config, incluir_pieza=True):
    """Nodo que publica la escena; importa ROS solo aquí."""
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, DurabilityPolicy
    from moveit_msgs.srv import ApplyPlanningScene
    from visualization_msgs.msg import MarkerArray

    class EscenaVirtual(Node):
        def __init__(self, config):
            super().__init__('escena_virtual_ajedrez')
            self.config = config
            self.aplicar = self.create_client(ApplyPlanningScene, '/apply_planning_scene')
            qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            self.publicador = self.create_publisher(MarkerArray, '/semillero/escena_virtual', qos)
            self.marcadores = marcas(config, incluir_pieza)

        def iniciar(self):
            if not self.aplicar.wait_for_service(timeout_sec=30):
                raise RuntimeError('MoveIt no ofrece /apply_planning_scene. Inicia la simulación primero.')
            solicitud = ApplyPlanningScene.Request()
            solicitud.scene.is_diff = True
            solicitud.scene.robot_state.is_diff = True
            solicitud.scene.world.collision_objects = objetos(self.config, incluir_pieza)
            # Al descubrir servicios DDS en WSL puede perderse la primera respuesta.
            # ADD con los mismos IDs reemplaza los objetos iniciales sin duplicarlos.
            for espera in (2, 3, 5):
                futuro = self.aplicar.call_async(solicitud)
                rclpy.spin_until_future_complete(self, futuro, timeout_sec=espera)
                if futuro.done():
                    break
                self.aplicar.remove_pending_request(futuro)
            if not futuro.done() or not futuro.result().success:
                raise RuntimeError('MoveIt no confirmó la incorporación de los objetos.')
            self.publicador.publish(self.marcadores)
            # Reenvía las marcas para suscriptores RViz que se conecten más tarde.
            self.create_timer(1.0, lambda: self.publicador.publish(self.marcadores))
            if not incluir_pieza:
                self.get_logger().info('Tablero añadido a MoveIt. La GUI publica la pieza del ciclo.')
                return
            self.get_logger().info(f'Tablero y {len(piezas_iniciales(self.config))} piezas fijas añadidos a MoveIt.')

    return EscenaVirtual(config)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--solo-tablero', action='store_true',
                        help='La GUI publica la pieza durante el ciclo simulado')
    args = parser.parse_args()
    config = cargar_config(args.config)
    import rclpy
    from rclpy.executors import ExternalShutdownException
    from rclpy.signals import SignalHandlerOptions

    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = crear_nodo(config, incluir_pieza=not args.solo_tablero)
    try:
        node.iniciar()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
