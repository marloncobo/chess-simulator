# Preparar el entorno

Si todavía no existe `.venv`, créalo con el lanzador de Python para Windows.

```powershell
py -m venv .venv
```

Instala las dependencias de interfaz y visión.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
.\.venv\Scripts\python.exe -m pip install ultralytics
```

Para usar el puente del iPhone, instala también Flask y pyOpenSSL.

```powershell
.\.venv\Scripts\python.exe -m pip install flask pyopenssl
```
