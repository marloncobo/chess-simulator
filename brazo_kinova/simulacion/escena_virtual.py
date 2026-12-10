#!/usr/bin/env python3
"""Tablero y pieza provisional: geometría de colisión en MoveIt y marcas en RViz.

La pieza es un cilindro, no una simulación física de un caballo ni un agarre.
No envía órdenes al brazo ni a la pinza. Requiere move_group iniciado.
Leer la configuración y calcular casillas no necesita ROS.
"""
import argparse
import json
import math
from pathlib import Path

from brazo_kinova.control.conversion import cargar_base, casilla_a_gui
from brazo_kinova.rutas import CONFIG as DIRECTORIO_CONFIG

FRAME = 'base_link'
TABLERO = 'semillero_tablero_virtual'
PIEZA = 'semillero_pieza_virtual'
CONFIG = DIRECTORIO_CONFIG / 'escena_virtual.json'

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
    casilla = config['casilla_pieza']
    if not isinstance(casilla, str) or len(casilla) != 2 or casilla[0] not in 'abcdefgh' or casilla[1] not in '12345678':
        raise ValueError('casilla_pieza debe estar entre a1 y h8, en minúsculas.')
    return config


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

    pieza = CollisionObject()
    pieza.id, pieza.header.frame_id = PIEZA, FRAME
    cilindro = SolidPrimitive()
    cilindro.type = SolidPrimitive.CYLINDER
    cilindro.dimensions = [float(config['altura_pieza_m']), config['diametro_pieza_m']/2]
    x, y = centro_casilla(config, config['casilla_pieza'])
    pieza.primitives = [cilindro]
    pieza.primitive_poses = [pose(x, y, config['superficie_z_m']+config['altura_pieza_m']/2)]
    pieza.operation = CollisionObject.ADD
    return [tablero, pieza]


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
        resultado.markers.append(marca_pieza(config, casilla=config['casilla_pieza']))
    for casilla in ('a1', 'h1', 'a8', 'h8'):
        x, y = centro_casilla(config, casilla)
        m = agregar(Marker.TEXT_VIEW_FACING, pose(x, y, z+0.006),
                    (0.0, 0.0, 0.018), (0.2, 0.7, 1.0, 1.0))
        m.text = casilla
    return resultado


def marca_pieza(config, *, casilla=None, altura_agarre=None, efector=None):
    from visualization_msgs.msg import Marker

    m = Marker()
    m.ns, m.id = 'semillero_pieza', 100
    m.type, m.action = Marker.CYLINDER, Marker.ADD
    altura = float(config['altura_pieza_m'])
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
    m.scale.x = m.scale.y = float(config['diametro_pieza_m'])
    m.scale.z = altura
    m.color.r = m.color.g = m.color.b = 0.95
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
            futuro = self.aplicar.call_async(solicitud)
            rclpy.spin_until_future_complete(self, futuro, timeout_sec=10)
            if not futuro.done() or not futuro.result().success:
                raise RuntimeError('MoveIt no confirmó la incorporación de los objetos.')
            self.publicador.publish(self.marcadores)
            # Reenvía las marcas para suscriptores RViz que se conecten más tarde.
            self.create_timer(1.0, lambda: self.publicador.publish(self.marcadores))
            if not incluir_pieza:
                self.get_logger().info('Tablero añadido a MoveIt. La GUI publica la pieza del ciclo.')
                return
            x, y = centro_casilla(self.config, self.config['casilla_pieza'])
            self.get_logger().info(
                f"Tablero y pieza añadidos a MoveIt. Pieza en {self.config['casilla_pieza']}: "
                f"x={x:.4f}, y={y:.4f}, base z={self.config['superficie_z_m']:.3f} m. "
                'Geometría provisional; aún no hay agarre ni física de contacto.')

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

    rclpy.init()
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
