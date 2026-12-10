#!/usr/bin/env python3
"""Coordenadas de cada casilla para el brazo, a partir de una casilla medida.

Fórmula: coordenada de la casilla = referencia ± lado · (casillas de diferencia).

La referencia está en base_tablero.json: la posición del montaje de la pinza
(end_effector_link) medida con la GUI de mover_xyz.py sobre el centro de una
casilla. Calibración del montaje real:

    - La línea entre las columnas d y e está alineada con la base: Z = 0.
    - La fila 8 es la más próxima a la base; su centro está en X = 0.15.
    - Por eso el centro de a8 es X = 0.15, Z = -0.175 (3.5 casillas de 0.05 m).

Sentido de los ejes de la GUI (X adelante, Y altura, Z izquierda/derecha):
    - De la fila 8 a la fila 1, X aumenta (el tablero se aleja de la base).
    - De la columna a a la h, Z aumenta (el brazo ve el tablero como las negras).

    X = X_ref + (fila_ref - fila) · lado
    Z = Z_ref + (columna - columna_ref) · lado      (a=0 … h=7)

Brazo.mover() recibe el frame ROS base_link, que es (X, Z, Y) de la GUI.

Las funciones *_camara usan el sistema de la cámara (origen a8, X hacia h8,
Y hacia a1, metros), como chess_simulator/coordenadas_tablero.py.

No usa ROS. Uso: python3 -m brazo_kinova.control.conversion e4 [a8 …]
"""
import json
import math
from pathlib import Path
import sys

from brazo_kinova.rutas import CONFIG

BASE = CONFIG / 'base_tablero.json'
ESTADOS = ('provisional', 'medido')
COLUMNAS = 'abcdefgh'


def _finito(valor, nombre):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        raise ValueError(f'{nombre} debe ser un número finito.')
    return float(valor)


def indices(casilla):
    """'a8' → (columna 0, fila 8). Rechaza todo lo que no sea a1…h8 en minúsculas."""
    if not isinstance(casilla, str) or len(casilla) != 2 or casilla[0] not in COLUMNAS or casilla[1] not in '12345678':
        raise ValueError(f'Casilla {casilla!r} inválida; use a1…h8.')
    return COLUMNAS.index(casilla[0]), int(casilla[1])


def validar_base(base):
    """Devuelve la base validada; rechaza estados desconocidos, faltantes y NaN."""
    if not isinstance(base, dict) or base.get('estado') not in ESTADOS:
        raise ValueError(f'estado debe ser uno de {ESTADOS}.')
    referencia = base.get('referencia')
    if not isinstance(referencia, dict):
        raise ValueError('Falta referencia con casilla, x y z (GUI de mover_xyz).')
    indices(referencia.get('casilla'))
    for eje in 'xz':
        _finito(referencia.get(eje), f'referencia.{eje}')
    lado = _finito(base.get('lado_casilla_m'), 'lado_casilla_m')
    if not 0 < lado < .2:
        raise ValueError('lado_casilla_m debe estar entre 0 y 0.2 m.')
    return base


def cargar_base(ruta=BASE):
    return validar_base(json.loads(Path(ruta).read_text(encoding='utf-8')))


def casilla_a_gui(casilla, base):
    """Centro de la casilla como (X, Z) de la GUI de mover_xyz, en metros."""
    validar_base(base)
    columna, fila = indices(casilla)
    ref = base['referencia']
    columna_ref, fila_ref = indices(ref['casilla'])
    lado = base['lado_casilla_m']
    return (ref['x'] + (fila_ref - fila)*lado,
            ref['z'] + (columna - columna_ref)*lado)


def gui_a_ros(x, y, z):
    """(X, Y, Z) de la GUI → (x, y, z) de base_link: X adelante, Z izquierda, Y arriba."""
    return x, z, y


def casilla_a_base(casilla, base, altura_y):
    """Centro de la casilla en base_link (lo que recibe Brazo.mover), con el
    montaje de la pinza a altura_y: la Y de la GUI, no una altura sobre el tablero."""
    x, z = casilla_a_gui(casilla, base)
    return gui_a_ros(x, _finito(altura_y, 'altura_y'), z)


def lado_tablero(base):
    """Lado del tablero completo (8 casillas), en metros."""
    return 8*validar_base(base)['lado_casilla_m']


def centro_casilla_camara(casilla, ancho_m, alto_m):
    """Centro de la casilla en el sistema de la cámara, igual que TableroFisico.centro."""
    columna, fila = indices(casilla)
    return (columna + .5)*ancho_m/8, (8 - fila + .5)*alto_m/8


def casilla_de_punto(x_cam, y_cam, ancho_m, alto_m):
    """Casilla que contiene (x_cam, y_cam); los bordes interiores van a la casilla
    siguiente, como int(x) en vision_vivo, y el borde exterior a la última."""
    if not (0 <= x_cam <= ancho_m and 0 <= y_cam <= alto_m):
        raise ValueError(f'Punto ({x_cam}, {y_cam}) fuera del tablero {ancho_m} × {alto_m} m.')
    columna = min(7, int(x_cam/(ancho_m/8)))
    fila = min(7, int(y_cam/(alto_m/8)))
    return COLUMNAS[columna] + str(8 - fila)


def main(argv=None):
    casillas = sys.argv[1:] if argv is None else argv
    base = cargar_base()
    if not casillas:
        casillas = [c + f for f in '87654321' for c in COLUMNAS]
    print(f"Referencia {base['referencia']['casilla']} ({base['estado']}); casilla de "
          f"{base['lado_casilla_m']:.3f} m. Coordenadas de la GUI de mover_xyz:")
    for casilla in casillas:
        try:
            x, z = casilla_a_gui(casilla, base)
        except ValueError as error:
            print(f'  {error}')
            return 2
        print(f'  {casilla}: X = {x:.3f}  Z = {z:+.3f}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
