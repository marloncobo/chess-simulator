"""Piezas editables y cambios de escena para la GUI simulada."""
from copy import deepcopy

from moveit_msgs.msg import AllowedCollisionEntry, AttachedCollisionObject, CollisionObject, PlanningSceneComponents
from moveit_msgs.srv import ApplyPlanningScene, GetPlanningScene
from rclpy.qos import DurabilityPolicy, QoSProfile
from visualization_msgs.msg import Marker, MarkerArray

from brazo_kinova.simulacion.escena_virtual import FRAME, Pieza, marca_pieza, objeto_pieza, piezas_iniciales

DEDOS = (
    "left_finger_dist_link", "right_finger_dist_link",
    "left_finger_prox_link", "right_finger_prox_link",
)


def permitir_contacto(matriz_original, objeto_id):
    """Permite contacto entre los dedos y esta pieza sin cambiar otras parejas."""
    matriz = deepcopy(matriz_original)
    predeterminados = dict(zip(matriz.default_entry_names, matriz.default_entry_values))
    for nombre in (objeto_id, *DEDOS):
        if nombre not in matriz.entry_names:
            valores = [predeterminados.get(nombre, predeterminados.get(otro, False))
                       for otro in matriz.entry_names]
            for fila, valor in zip(matriz.entry_values, valores):
                fila.enabled = [*fila.enabled, valor]
            matriz.entry_names.append(nombre)
            matriz.entry_values.append(AllowedCollisionEntry(enabled=[*valores, False]))
    objeto = matriz.entry_names.index(objeto_id)
    for dedo in DEDOS:
        indice = matriz.entry_names.index(dedo)
        matriz.entry_values[objeto].enabled[indice] = True
        matriz.entry_values[indice].enabled[objeto] = True
    return matriz


class TableroEditable:
    def __init__(self, nodo, config, efector):
        self.config = config
        self.efector = efector
        self.piezas = piezas_iniciales(config, editable=True)
        self.en_pinza = None
        self.siguiente_id = max((pieza.id for pieza in self.piezas.values()), default=99) + 1
        self.aplicar = nodo.create_client(ApplyPlanningScene, "/apply_planning_scene")
        self.consultar = nodo.create_client(GetPlanningScene, "/get_planning_scene")
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.publicador = nodo.create_publisher(MarkerArray, "/semillero/escena_virtual", qos)
        self.borradas = set()

    def nueva_pieza(self, casilla, tipo, color):
        anterior = self.piezas.get(casilla)
        if anterior is not None:
            return Pieza(anterior.id, tipo, color)
        pieza = Pieza(self.siguiente_id, tipo, color)
        self.siguiente_id += 1
        return pieza

    def cambiar(self, *, mundo=(), adjuntas=(), matriz=None):
        solicitud = ApplyPlanningScene.Request()
        solicitud.scene.is_diff = True
        solicitud.scene.robot_state.is_diff = True
        solicitud.scene.world.collision_objects = list(mundo)
        solicitud.scene.robot_state.attached_collision_objects = list(adjuntas)
        if matriz is not None:
            solicitud.scene.allowed_collision_matrix = matriz
        return self.aplicar.call_async(solicitud)

    def leer_matriz(self):
        solicitud = GetPlanningScene.Request()
        solicitud.components.components = PlanningSceneComponents.ALLOWED_COLLISION_MATRIX
        return self.consultar.call_async(solicitud)

    def cargar(self):
        return self.cambiar(mundo=[self.objeto(casilla, pieza) for casilla, pieza in self.piezas.items()])

    def objeto(self, casilla, pieza):
        return objeto_pieza(self.config, pieza, casilla=casilla)

    def adjuntar(self, pieza, altura_agarre):
        objeto = objeto_pieza(self.config, pieza, efector=self.efector, altura_agarre=altura_agarre)
        adjunto = AttachedCollisionObject(link_name=self.efector, object=objeto,
                                          touch_links=list(DEDOS))
        return self.cambiar(adjuntas=[adjunto])

    def separar(self, pieza):
        objeto = CollisionObject(id=pieza.objeto_id, operation=CollisionObject.REMOVE)
        return self.cambiar(adjuntas=[AttachedCollisionObject(link_name=self.efector, object=objeto)])

    def quitar(self, pieza):
        objeto = CollisionObject(id=pieza.objeto_id, operation=CollisionObject.REMOVE)
        return self.cambiar(mundo=[objeto])

    def publicar(self, altura_agarre):
        marcas = [marca_pieza(self.config, casilla=casilla, tipo=pieza.tipo,
                              color=pieza.color, id_pieza=pieza.id)
                  for casilla, pieza in self.piezas.items()]
        if self.en_pinza is not None:
            pieza = self.en_pinza
            marcas.append(marca_pieza(self.config, efector=self.efector, altura_agarre=altura_agarre,
                                      tipo=pieza.tipo, color=pieza.color, id_pieza=pieza.id))
        for id_pieza in sorted(self.borradas):
            marca = Marker(ns="semillero_pieza", id=id_pieza, action=Marker.DELETE)
            marca.header.frame_id = FRAME
            marcas.append(marca)
        self.publicador.publish(MarkerArray(markers=marcas))
