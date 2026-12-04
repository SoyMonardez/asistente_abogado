# Levanta el asistente en esta computadora: API (puerto 8010), trabajador y pantalla (http://localhost:5180).
# Usa la configuración de .env (modo de IA, voz y claves). Para cortar, cerrá las tres ventanas que abre.
# Los puertos 8000 y 5173 los usa Docker en esta compu; por eso van 8010 y 5180.
$raiz = $PSScriptRoot
$backend = Join-Path $raiz "backend"

Start-Process -FilePath (Join-Path $backend ".venv\Scripts\uvicorn.exe") -WorkingDirectory $backend `
  -ArgumentList "--factory app.main:crear_app --host 127.0.0.1 --port 8010 --no-access-log"
Start-Process -FilePath (Join-Path $backend ".venv\Scripts\python.exe") -WorkingDirectory $backend `
  -ArgumentList "-m app.trabajador --tipos investigacion,transcripcion"

$env:WEB_PUERTO = "5180"
$env:API_URL = "http://127.0.0.1:8010"
Start-Process -FilePath "npm.cmd" -WorkingDirectory (Join-Path $raiz "web") -ArgumentList "run dev"

Start-Sleep -Seconds 4
Start-Process "http://localhost:5180"
