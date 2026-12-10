# Cámaras y calibración

## Dos cámaras locales

Comprueba las fuentes de vídeo y luego activa la detección. Cierra la primera ventana antes de ejecutar el segundo comando. Ajusta los índices a tu equipo.

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 0 1
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 0 1 --detectar
```

## Webcam e iPhone

En una terminal, inicia el puente.

```powershell
.\.venv\Scripts\python.exe puente_iphone.py
```

Conecta el PC y el iPhone a la misma red. Abre en Safari la dirección HTTPS que imprime el puente, da permiso a la cámara e inicia la transmisión. Deja el puente abierto y ejecuta la detección en otra terminal. Este ejemplo usa la webcam con índice `1`.

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 1 http://127.0.0.1:5002/stream --detectar
```

## Calibración

Pulsa **1** y **2** en la ventana de cámaras. Marca las esquinas exteriores en el orden **a8, h8, h1, a1**. Si conservas el montaje, pulsa **L** para cargar la calibración guardada.

Si tienes un perfil físico, indica su ruta y el identificador de tu montaje.

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 0 1 --detectar --tablero config/tablero.json --contexto-calibracion montaje-v1
```

Consulta el formato y la verificación de medidas en la [guía de calibración física](../CALIBRACION_FISICA.md).
