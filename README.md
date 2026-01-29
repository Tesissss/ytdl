# YTDownloader
## Sylphiette's Team

Aplicación web para la **descarga de videos y audios de YouTube**, con soporte para búsqueda, obtención de información detallada del contenido y descargas optimizadas.

El backend está desarrollado con **FastAPI**, y el frontend utiliza **HTML/CSS/JavaScript**, apoyándose en **yt-dlp** y **FFmpeg** para el procesamiento multimedia.

---

## Información General

▸ Equipo: Sylphiette's Team  
▸ Autor de la adaptación: I'm Fz ~  
▸ GitHub: https://github.com/FzTeis  

---

## Funcionalidades

▸ Búsqueda de videos de YouTube  
▸ Información detallada del video (título, duración, resoluciones, bitrates, subtítulos)  
▸ Descarga de video en resoluciones específicas  
▸ Descarga de audio con selección de bitrate  
▸ Descarga de videos con subtítulos  
▸ Descarga de playlists  
▸ Optimización de descargas  
▸ Bloqueo automático de IP (35 solicitudes por minuto)

---

## Requisitos del Sistema

▸ Python 3.8 o superior  
▸ FFmpeg  
▸ Navegador web moderno  
▸ Conexión a Internet  

---

## Dependencias

Dependencias principales del backend:

▸ fastapi  
▸ uvicorn  
▸ yt-dlp  

Instalación mediante pip :

```bash
pip install -r requirements.txt

```
Despliegue con pm2 :

```bash
pm2 start "python3 -m uvicorn main:app --host 0.0.0.0 --port 8000" --name ytdl
```