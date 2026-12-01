"""Conversión de coordenadas de la cámara (origen a8) a base_link del brazo.

Cámara (chess_simulator/coordenadas_tablero.py): origen en la esquina a8,
X hacia h8 (ancho, a→h), Y hacia a1 (alto, 8→1), metros.
Brazo (base_link): +X recorre las filas 1→8, +Y las columnas a→h.

La relación entre ambos sistemas está en base_tablero.json: dónde queda la
esquina a8 vista desde la base y el giro alrededor de Z. Con 90°:
    x_base = a8.x - y_cam
    y_base = a8.y + x_cam
Mientras "estado" sea "provisional", los valores salen de la escena virtual y
no de una medición; se reemplazan con medidas reales en la Fase 2.

No usa ROS: solo cálculos.
"""
import json
import math
from pathlib import Path

BASE = Path(__file__).with_name('base_tablero.json')
ESTADOS = ('provisional', 'medido')


def _finito(valor, nombre):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        raise ValueError(f'{nombre} debe ser un número finito.')
    return float(valor)


def validar_base(base):
    """Devuelve la base validada; rechaza estados desconocidos, faltantes y NaN."""
    if not isinstance(base, dict) or base.get('estado') not in ESTADOS:
        raise ValueError(f'estado debe ser uno de {ESTADOS}.')
    esquina = base.get('esquina_a8_en_base_m')
    if not isinstance(esquina, dict):
        raise ValueError('Falta esquina_a8_en_base_m con x, y, z.')
    for eje in 'xyz':
        _finito(esquina.get(eje), f'esquina_a8_en_base_m.{eje}')
    _finito(base.get('rotacion_z_grados'), 'rotacion_z_grados')
    return base


def cargar_base(ruta=BASE):
    return validar_base(json.loads(Path(ruta).read_text(encoding='utf-8')))


def de_camara_a_base(x_cam, y_cam, base, ancho_m, alto_m, altura_pieza_m=0.0):
    """(x_cam, y_cam) en metros desde a8 → (x, y, z) en base_link.

    z = superficie del tablero (esquina_a8.z) + altura de la pieza.
    """
    validar_base(base)
    ancho_m, alto_m = _finito(ancho_m, 'ancho_m'), _finito(alto_m, 'alto_m')
    if ancho_m <= 0 or alto_m <= 0:
        raise ValueError('Ancho y alto deben ser mayores que cero.')
    altura_pieza_m = _finito(altura_pieza_m, 'altura_pieza_m')
    if altura_pieza_m < 0:
        raise ValueError('altura_pieza_m no puede ser negativa.')
    x_cam, y_cam = _finito(x_cam, 'x_cam'), _finito(y_cam, 'y_cam')
    if not (0 <= x_cam <= ancho_m and 0 <= y_cam <= alto_m):
        raise ValueError(f'Punto ({x_cam}, {y_cam}) fuera del tablero {ancho_m} × {alto_m} m.')
    esquina = base['esquina_a8_en_base_m']
    giro = math.radians(base['rotacion_z_grados'])
    c, s = math.cos(giro), math.sin(giro)
    return (esquina['x'] + c*x_cam - s*y_cam,
            esquina['y'] + s*x_cam + c*y_cam,
            esquina['z'] + altura_pieza_m)


def centro_casilla_camara(casilla, ancho_m, alto_m):
    """Centro de la casilla en el sistema de la cámara, igual que TableroFisico.centro."""
    if not isinstance(casilla, str) or len(casilla) != 2 or casilla[0] not in 'abcdefgh' or casilla[1] not in '12345678':
        raise ValueError('Casilla inválida; use a1…h8.')
    return (('abcdefgh'.index(casilla[0]) + .5)*ancho_m/8,
            (8 - int(casilla[1]) + .5)*alto_m/8)


def casilla_de_punto(x_cam, y_cam, ancho_m, alto_m):
    """Casilla que contiene (x_cam, y_cam); los bordes interiores van a la casilla
    siguiente, como int(x) en vision_vivo, y el borde exterior a la última."""
    if not (0 <= x_cam <= ancho_m and 0 <= y_cam <= alto_m):
        raise ValueError(f'Punto ({x_cam}, {y_cam}) fuera del tablero {ancho_m} × {alto_m} m.')
    columna = min(7, int(x_cam/(ancho_m/8)))
    fila = min(7, int(y_cam/(alto_m/8)))
    return 'abcdefgh'[columna] + str(8 - fila)


def casilla_a_base(casilla, base, ancho_m, alto_m, altura_m=0.0):
    """Centro de la casilla en base_link, a altura_m sobre la superficie."""
    return de_camara_a_base(*centro_casilla_camara(casilla, ancho_m, alto_m),
                            base, ancho_m, alto_m, altura_m)
