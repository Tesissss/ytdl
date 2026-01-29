from fastapi import FastAPI, Request, Query, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import httpx
from selectolax.parser import HTMLParser
import yt_dlp
import os
import asyncio
from datetime import datetime, timedelta
from urllib.parse import quote
import io
import logging
import subprocess
import base64
from collections import defaultdict
import json
import psutil
import platform
import time
from typing import Union, Literal
from zipfile import ZipFile
import shutil
import tempfile
import uuid

SPOTIFY_CLIENT_ID = "isitokenkalian ambil di Spotify developer"
SPOTIFY_CLIENT_SECRET = "isitokenkalian ambil di Spotify developer"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_URL = "https://api.spotify.com/v1"

OUTPUT_DIR = "storage"
SPOTIFY_OUTPUT_DIR = "spotify_storage"
COOKIES_FILE = "yt.txt"
BANNED_IP_FILE = "bannedip.json"
MAX_REQUESTS_PER_MINUTE = 35

DOMAIN= ""

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(SPOTIFY_OUTPUT_DIR, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

server_start_time = time.time()
total_request_count = 0
request_counter = defaultdict(list)

_spotify_token: str | None = None
_spotify_token_expiry: float = 0.0
_spotify_lock = asyncio.Lock()

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(timeout=30)
    try:
        yield
    finally:
        await app.state.http.aclose()

app = FastAPI(
    title="YT-DL Powered by Sylphiette's Team",
    description="API para descargar vídeos y audios de YouTube.",
    version="4.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def sanitize_filename(filename: str) -> str:
    return "".join(c if ord(c) < 128 else "_" for c in filename)

async def create_temp_cookies_file() -> str:
    """Create a temporary copy of cookies file to prevent yt-dlp from modifying the original"""
    temp_dir = tempfile.gettempdir()
    temp_cookies_path = os.path.join(temp_dir, f"yt_cookies_{uuid.uuid4().hex}.txt")

    def _copy():
        if os.path.exists(COOKIES_FILE):
            shutil.copy2(COOKIES_FILE, temp_cookies_path)
        else:
            # Create empty file if original doesn't exist
            open(temp_cookies_path, 'a').close()
        return temp_cookies_path

    return await asyncio.to_thread(_copy)

async def cleanup_temp_cookies(cookies_path: str):
    """Delete temporary cookies file"""
    def _delete():
        try:
            if os.path.exists(cookies_path):
                os.remove(cookies_path)
        except Exception as e:
            logger.warning(f"Failed to delete temp cookies: {e}")
    await asyncio.to_thread(_delete)

async def get_video_duration(file_path: str) -> int:
    """Get video/audio duration in seconds using ffprobe"""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        duration = float(stdout.decode().strip())
        return int(duration)
    except Exception as e:
        logger.error(f"No se pudo obtener la duración para {file_path}: {e}")
        return 0

async def delete_file_after_delay(file_path: str, delay: int = 600):
    await asyncio.sleep(delay)
    try:
        os.remove(file_path)
        logger.info(f"Archivo {file_path} eliminado después de {delay} segundos")
    except FileNotFoundError:
        logger.warning(f"No se encontró el archivo {file_path} al intentar eliminarlo")
    except Exception as e:
        logger.error(f"No se pudo eliminar el archivo {file_path}: {e}")

async def load_banned_ips() -> set[str]:
    def _read():
        try:
            with open(BANNED_IP_FILE, "r") as f:
                data = json.load(f)
            return set(data)
        except (FileNotFoundError, json.JSONDecodeError):
            return set()
    return await asyncio.to_thread(_read)

async def save_banned_ips(banned_ips: set[str]):
    def _write():
        with open(BANNED_IP_FILE, "w") as f:
            json.dump(list(banned_ips), f)
    await asyncio.to_thread(_write)

async def block_ip_with_ufw(ip: str):
    try:
        proc = await asyncio.create_subprocess_exec(
            "sudo", "ufw", "deny", "from", ip,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        logger.warning(f"IP {ip} bloqueada vía ufw")
    except Exception as e:
        logger.error(f"No se pudo bloquear la IP {ip} con ufw: {e}")

@app.middleware("http")
async def log_requests(request: Request, call_next):
    global total_request_count
    total_request_count += 1

    start_time = datetime.now()

    forwarded_for = request.headers.get("X-Forwarded-For")
    client_ip = forwarded_for.split(",")[0].strip() if forwarded_for else request.client.host

    banned_ips = await load_banned_ips()
    if client_ip in banned_ips:
        return JSONResponse(
            status_code=403,
            content={"message": "Lo lamento, se han detectado múltiples solicitudes de esta IP por lo que se ha bloqueado. Si crees que es un error contactame vía WhatsApp : wa.me/522431268546"},
        )

    current_time = datetime.now()
    request_counter[client_ip].append(current_time)
    request_counter[client_ip] = [t for t in request_counter[client_ip] if t > current_time - timedelta(minutes=1)]

    if len(request_counter[client_ip]) > MAX_REQUESTS_PER_MINUTE:
        await block_ip_with_ufw(client_ip)
        banned_ips.add(client_ip)
        await save_banned_ips(banned_ips)
        request_counter[client_ip] = []

    logger.info(f"Request from {client_ip} {request.method} {request.url}")

    response = await call_next(request)

    process_time_ms = (datetime.now() - start_time).total_seconds() * 1000
    logger.info(f"Response {response.status_code} in {process_time_ms:.2f} ms")
    return response

@app.get("/", summary="Home", description="Muestra la página principal")
async def root():
    html_path = "./ytdl/index.html"
    if os.path.exists(html_path):
        return FileResponse(html_path)
    return JSONResponse(status_code=404, content={"error": "index.html file not found"})


async def ytdlp_extract(opts: dict, query: str, download: bool, use_temp_cookies: bool = True):
    """Extract info using yt-dlp with optional temporary cookies"""
    temp_cookies = None
    try:
        if use_temp_cookies and "cookiefile" in opts:
            temp_cookies = await create_temp_cookies_file()
            opts = opts.copy()
            opts["cookiefile"] = temp_cookies

        def _run():
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(query, download=download)

        return await asyncio.to_thread(_run)
    finally:
        if temp_cookies:
            await cleanup_temp_cookies(temp_cookies)

@app.get("/search/", summary="Búsqueda de videos, música y listas de reproducción en YouTube")
async def search_video(
    query: str = Query(..., description="Palabras clave de búsqueda para YouTube"),
    type: str = Query("video", description="Tipo de búsqueda: vídeo, lista de reproducción o música", enum=["video", "playlist", "music"]),
    limit: int = Query(5, ge=1, le=25),
):
    try:
        ydl_opts = {"quiet": True, "cookiefile": COOKIES_FILE}
        search_query = f"ytsearch{limit}:{query}"
        search_result = await ytdlp_extract(ydl_opts, search_query, download=False)

        entries = search_result.get("entries", [])
        if type == "playlist":
            results = [
                {"title": v.get("title"), "url": v.get("webpage_url"), "id": v.get("id")}
                for v in entries
                if v and v.get("webpage_url") and "/playlist" in v.get("webpage_url", "")
            ]
        elif type == "music":
            results = [
                {"title": v.get("title"), "url": v.get("webpage_url"), "id": v.get("id")}
                for v in entries
                if v and v.get("webpage_url")
            ]
        else:
            results = [
                {"title": v.get("title"), "url": v.get("webpage_url"), "id": v.get("id")}
                for v in entries
                if v and v.get("webpage_url")
            ]

        logger.info(f"search | Query: {query} | Type: {type} | Results: {len(results)}")
        return {"results": results}
    except Exception as e:
        logger.error(f"search | Query: {query} | Type: {type} | Error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/mp4/", summary="Descargar vídeo de YouTube")
async def download_video(
    background_tasks: BackgroundTasks,
    url: str = Query(...),
    resolution: int = Query(720),
    mode: str = Query("url"),
):
    if mode not in ["url", "buffer"]:
        return JSONResponse(status_code=400, content={"error": "Modo de descarga no válido. Usar 'url' o 'buffer'.."})
    try:
        ydl_opts = {
            "format": f"bestvideo[height<={resolution}][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "outtmpl": os.path.join(OUTPUT_DIR, "%(title)s_%(height)sp.%(ext)s"),
            "cookiefile": COOKIES_FILE,
            "merge_output_format": "mp4",
            "quiet": True,
            "noplaylist": True,
            "remote_components": ["ejs:github"]
        }
        info = await ytdlp_extract(ydl_opts, url, download=True)

        def _prepare_name():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                return ydl.prepare_filename(info)
        file_path = await asyncio.to_thread(_prepare_name)

        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Archivo no encontrado después de la descarga: {file_path}")

        background_tasks.add_task(delete_file_after_delay, file_path)

        if mode == "url":
            return {
                "title": info["title"],
                "thumbnail": info.get("thumbnail"),
                "dl_url": f"{DOMAIN}/download/file/{quote(os.path.basename(file_path))}",
            }

        with open(file_path, "rb") as f:
            video_buffer = io.BytesIO(f.read())
        return StreamingResponse(
            video_buffer,
            media_type="video/mp4",
            headers={"Content-Disposition": f"attachment; filename={os.path.basename(file_path)}"},
        )
    except yt_dlp.utils.DownloadError as e:
        logger.error(f"download | URL: {url} | yt_dlp Error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})
    except Exception as e:
        logger.error(f"download | URL: {url} | General Error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})



@app.get("/mp3", summary="Descarga de audio de YouTube (máximo 45 minutos, convertir a MP3)")
async def download_audio(
    background_tasks: BackgroundTasks,
    url: str = Query(...),
    mode: str = Query("url"),
    bitrate: int = Query(128, ge=32, le=320, description="Bitrate MP3 kbps"),
):
    if mode not in ["url", "buffer"]:
        return JSONResponse(status_code=400, content={"error": "Modo de descarga no válido. Usa 'url' o 'buffer'.."})
    try:
        # Get info first to check duration
        info_opts = {
            "quiet": True,
            "cookiefile": COOKIES_FILE,
            "no_warnings": True,
        }
        info = await ytdlp_extract(info_opts, url, download=False)

        # Check duration (45 minutes = 2700 seconds)
        duration = info.get("duration", 0)
        MAX_DURATION = 45 * 60  # 45 minutes in seconds

        if duration and duration > MAX_DURATION:
            return JSONResponse(
                status_code=400,
                content={
                    "error": f"Audio terlalu panjang. Maksimal 45 menit. Durasi video: {duration // 60} menit {duration % 60} detik"
                }
            )

        # Download audio
        out_template = os.path.join(OUTPUT_DIR, "%(title)s_audio_src.%(ext)s")
        ydl_opts = {
            "outtmpl": out_template,
            "format": "bestaudio/best",
            "cookiefile": COOKIES_FILE,
            "prefer_ffmpeg": True,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "remote_components": ["ejs:github"]
        }
        info = await ytdlp_extract(ydl_opts, url, download=True)

        src_ext = info.get("ext", "webm")
        src_path = os.path.join(OUTPUT_DIR, f"{sanitize_filename(info['title'])}_audio_src.{src_ext}")
        mp3_filename = f"{sanitize_filename(info['title'])}.mp3"
        mp3_path = os.path.join(OUTPUT_DIR, mp3_filename)

        # Find source file
        if not os.path.exists(src_path):
            candidates = [
                os.path.join(OUTPUT_DIR, f"{sanitize_filename(info['title'])}_audio_src.{src_ext}"),
                os.path.join(OUTPUT_DIR, f"{info['title']}_audio_src.{src_ext}"),
            ]
            src_path = next((p for p in candidates if os.path.exists(p)), None)

        if not src_path or not os.path.exists(src_path):
            return JSONResponse(status_code=500, content={"error": "No se encontró el archivo de origen del audio después de la descarga."})

        # Always convert to MP3
        logger.info(f"Converting audio to MP3: {src_path} -> {mp3_path}")

        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            "-i", src_path,
            "-vn",
            "-ar", "44100",
            "-ac", "2",
            "-b:a", f"{bitrate}k",
            mp3_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

        # Cleanup source file
        try:
            os.remove(src_path)
        except Exception:
            pass

        if not os.path.exists(mp3_path):
            return JSONResponse(status_code=500, content={"error": "La conversión de MP3 falló."})

        file_size = os.path.getsize(mp3_path)
        background_tasks.add_task(delete_file_after_delay, mp3_path)

        if mode == "url":
            return JSONResponse(
                content={
                    "title": info["title"],
                    "filesize": file_size,
                    "bitrate": bitrate,
                    "duration_seconds": duration,
                    "format": "MP3",
                    "dl_url": f"{DOMAIN}/download/file/{quote(os.path.basename(mp3_path))}",
                    "status": "Success",
                }
            )

        with open(mp3_path, "rb") as f:
            audio_buffer = io.BytesIO(f.read())
        return StreamingResponse(
            audio_buffer,
            media_type="audio/mpeg",
            headers={"Content-Disposition": f"attachment; filename={os.path.basename(mp3_path)}"},
        )
    except yt_dlp.utils.DownloadError as e:
        logger.error(f"download/audio | URL: {url} | yt_dlp Error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})
    except Exception as e:
        logger.error(f"download/audio | URL: {url} | General Error: {e}", exc_info=True)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/stats", summary="Ver estadísticas del servidor")
async def server_stats():
    try:
        uptime_seconds = int(time.time() - server_start_time)
        uptime_string = str(timedelta(seconds=uptime_seconds))

        cpu_freq = psutil.cpu_freq()
        virtual_mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        load_avg = os.getloadavg() if hasattr(os, "getloadavg") else (0, 0, 0)

        return {
            "uptime": uptime_string,
            "uptime_seconds": uptime_seconds,
            "total_request": total_request_count,
            "cpu_usage_percent": psutil.cpu_percent(interval=None),
            "cpu_cores_logical": psutil.cpu_count(logical=True),
            "cpu_cores_physical": psutil.cpu_count(logical=False),
            "cpu_frequency_mhz": {
                "current": cpu_freq.current if cpu_freq else None,
                "min": cpu_freq.min if cpu_freq else None,
                "max": cpu_freq.max if cpu_freq else None,
            },
            "ram": {
                "total_mb": round(virtual_mem.total / 1024 / 1024, 2),
                "available_mb": round(virtual_mem.available / 1024 / 1024, 2),
                "used_percent": virtual_mem.percent,
            },
            "disk": {
                "total_gb": round(disk.total / 1024 / 1024 / 1024, 2),
                "used_gb": round(disk.used / 1024 / 1024 / 1024, 2),
                "free_gb": round(disk.free / 1024 / 1024 / 1024, 2),
                "used_percent": disk.percent,
            },
            "load_average": {"1_min": load_avg[0], "5_min": load_avg[1], "15_min": load_avg[2]},
            "platform": platform.platform(),
            "python_version": platform.python_version(),
        }
    except Exception as e:
        logger.error(f"server_stats | Error: {e}", exc_info=True)
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.get("/download/file/{filename}", summary="Descargar archivo")
async def download_file(filename: str):
    file_path = os.path.join(OUTPUT_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(file_path, filename=filename)
    return JSONResponse(status_code=404, content={"error": "Archivo no encontrado"})
