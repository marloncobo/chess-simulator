# Brazo Kinova Gen3 Lite

Control compartido con ROS 2 Humble y MoveIt 2 para el Gen3 Lite y su pinza 2F.
El grupo de planificación es `arm` y el montaje de la pinza es
`end_effector_link`.

## Estructura

| Ubicación | Contenido |
|---|---|
| [control](control) | GUI XYZ, conversión de casillas, agarre y ciclo cámara → brazo |
| [simulacion](simulacion) | Tablero y modelos 3D para RViz, escena de MoveIt y evaluación de alcance |
| [real](real) | Lanzador del controlador Kortex, MoveIt, RViz y la GUI del brazo físico |
| [config](config) | Referencia medida del tablero, alturas y pinza, geometría virtual y vista de RViz |
| [ejemplos](ejemplos) | JSON de detección para probar el flujo de planificación |
| [cinematica_local](cinematica_local/README.md) | Experimentos independientes de cinemática y control directo |

## Guías

- [Instalación y partida en Ubuntu nativo](../docs/INSTALACION_UBUNTU.md)
- [Comandos del Kinova](../docs/comandos/kinova.md)
- [Simulación en Windows y WSL](../docs/KINOVA_SIMULACION_WSL.md)
- [Conexión al Kinova físico](../docs/BRAZO_REAL_WSL.md)
- [Control XYZ, coordenadas y ciclo por cámara](../docs/KINOVA_CONTROL.md)
- [Informe de alcance](../docs/ALCANCE_KINOVA_LITE.md)

Desde PowerShell en la raíz del proyecto, inicia la simulación.

```powershell
.\brazo_kinova\simular_brazo_wsl.cmd
```

Los lanzadores de simulación están en esta carpeta. Ejecuta los módulos Python
del Kinova con `python3 -m brazo_kinova.…` desde la raíz del proyecto en Ubuntu,
según el comando indicado en cada guía.
