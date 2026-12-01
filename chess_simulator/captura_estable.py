"""Disparador de foto: espera a que la escena quede quieta. No abre cámaras.

Pendiente: la diferencia se mide sobre la imagen completa que se le pase, así
que un movimiento pequeño (una pieza en una esquina) puede quedar por debajo
del umbral. Con la cámara en vivo conviene pasar solo el tablero enderezado,
como hace vision_vivo.FiltroEscena.
"""
import math

import cv2
import numpy as np


def _gris(cuadro):
    imagen = np.asarray(cuadro)
    if imagen.size == 0:
        raise ValueError("Cuadro vacío")
    if imagen.ndim == 2:
        return imagen
    if imagen.ndim == 3 and imagen.shape[2] == 3:
        return cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)
    raise ValueError("Cada cuadro debe ser gris (alto×ancho) o BGR (alto×ancho×3)")


def diferencia(a, b):
    """Diferencia absoluta promedio en escala de grises (0-255) entre dos cuadros."""
    a, b = _gris(a), _gris(b)
    if a.shape != b.shape:
        raise ValueError("Los cuadros deben tener el mismo tamaño")
    return float(np.mean(cv2.absdiff(a, b)))


def esperar_quietud(cuadros, umbral, frames_minimos):
    """Índice del último cuadro de la primera racha quieta, o None.

    Una racha quieta son frames_minimos cambios seguidos con diferencia menor
    que umbral. Cualquier cambio grande reinicia la cuenta, así que el índice
    devuelto nunca corresponde a una escena en movimiento. Los cuadros se leen
    de uno en uno: sirve con una lista o con un generador de la cámara.
    """
    if isinstance(umbral, bool) or not isinstance(umbral, (int, float)) or not math.isfinite(umbral) or umbral <= 0:
        raise ValueError("umbral debe ser un número positivo finito")
    if isinstance(frames_minimos, bool) or not isinstance(frames_minimos, int) or frames_minimos < 1:
        raise ValueError("frames_minimos debe ser un entero mayor o igual que 1")
    anterior, racha = None, 0
    for i, cuadro in enumerate(cuadros):
        actual = _gris(cuadro)
        if anterior is not None:
            racha = racha + 1 if diferencia(anterior, actual) < umbral else 0
            if racha >= frames_minimos:
                return i
        anterior = actual
    return None
