"""Disparador de foto: espera a que la escena quede quieta. No abre cámaras.

La diferencia se mide sobre la imagen completa que se le pase, así que un
movimiento pequeño (una pieza en una esquina) puede quedar por debajo del
umbral. Con la cámara en vivo se pasa tablero_enderezado(), que recorta solo
el tablero; aun así, el umbral está sin ajustar con la cámara real.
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


def tablero_enderezado(frame, esquinas, lado=160):
    """Solo el tablero, visto desde arriba, en gris y suavizado (como FiltroEscena)."""
    from chess_simulator.vision_vivo import homografia
    h = np.diag([lado/8, lado/8, 1.]) @ homografia(esquinas)
    gris = _gris(cv2.warpPerspective(np.asarray(frame), h, (lado, lado)))
    return cv2.GaussianBlur(gris, (5, 5), 0)


class Quietud:
    """Versión de esperar_quietud que recibe un cuadro cada vez (cámara en vivo).

    agregar() devuelve True cuando ese cuadro cierra una racha quieta;
    secuencia guarda el identificador del último cuadro recibido.
    """

    def __init__(self, umbral, frames_minimos):
        if isinstance(umbral, bool) or not isinstance(umbral, (int, float)) or not math.isfinite(umbral) or umbral <= 0:
            raise ValueError("umbral debe ser un número positivo finito")
        if isinstance(frames_minimos, bool) or not isinstance(frames_minimos, int) or frames_minimos < 1:
            raise ValueError("frames_minimos debe ser un entero mayor o igual que 1")
        self.umbral, self.frames_minimos = umbral, frames_minimos
        self.reiniciar()

    def reiniciar(self):
        self.anterior, self.racha, self.secuencia = None, 0, None

    def agregar(self, cuadro, secuencia=None):
        actual = _gris(cuadro)
        if self.anterior is not None:
            self.racha = self.racha + 1 if diferencia(self.anterior, actual) < self.umbral else 0
        self.anterior, self.secuencia = actual, secuencia
        return self.racha >= self.frames_minimos


def esperar_quietud(cuadros, umbral, frames_minimos):
    """Índice del último cuadro de la primera racha quieta, o None.

    Una racha quieta son frames_minimos cambios seguidos con diferencia menor
    que umbral. Cualquier cambio grande reinicia la cuenta, así que el índice
    devuelto nunca corresponde a una escena en movimiento. Los cuadros se leen
    de uno en uno: sirve con una lista o con un generador de la cámara.
    """
    quietud = Quietud(umbral, frames_minimos)
    for i, cuadro in enumerate(cuadros):
        if quietud.agregar(cuadro, i):
            return i
    return None
