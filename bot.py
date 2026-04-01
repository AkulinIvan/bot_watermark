import os
import uuid
import asyncio
import logging
import json
import aiohttp
from pathlib import Path
from typing import Optional, List, Dict
from dotenv import load_dotenv
from PIL import Image
import filetype


# Импортируем настройки из params.py
from params import config

# Импортируем InlineKeyboardBuilder
from maxapi.utils.inline_keyboard import InlineKeyboardBuilder

# Загружаем переменные окружения
load_dotenv()

# Проверяем наличие moviepy для видео
try:
    from moviepy import VideoFileClip, CompositeVideoClip, ImageClip
    MOVIEPY_AVAILABLE = True
except ImportError:
    MOVIEPY_AVAILABLE = False
    print("Warning: MoviePy not installed. Video watermarking will be disabled.")

# Импорты для maxapi
from maxapi import Bot, Dispatcher
from maxapi.context.context import MemoryContext as Context
from maxapi.types import Message, InputMedia
from maxapi.enums.sender_action import SenderAction
from maxapi.enums.parse_mode import ParseMode
from maxapi.filters.command import Command

# Настройка логирования
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE = os.getenv("LOG_FILE", "bot.log")

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ============= Конфигурация из params.py =============
class BotConfig:
    # Токен бота
    TOKEN = config.bot_token
    
    # Директории
    DATA_DIR = Path(config.dataDir)
    WATERMARKS_DIR = Path(config.imageDir)
    TEMP_DIR = Path(os.getenv("TEMP_DIR", "temp"))
    
    # Настройки обработки
    MAX_FILE_SIZE_MB = config.max_file_size_mb
    MAX_IMAGE_SIZE = config.max_image_size
    
    # Настройки квадрата
    SQUARE = config.square
    SQUARE_SIZE = config.size["width"]
    VERTICAL_SQUARE = config.vertical_square
    HORISONTAL_SQUARE = config.horisontal_square
    
    # Отступы
    MARGIN_LEFT = config.margin["left"]
    MARGIN_RIGHT = config.margin["right"]
    MARGIN_TOP = config.margin["top"]
    MARGIN_BOTTOM = config.margin["bottom"]
    MIN_LEFT = config.margin["min_left"]
    MIN_RIGHT = config.margin["min_right"]
    MIN_TOP = config.margin["min_top"]
    MIN_BOTTOM = config.margin["min_bottom"]
    
    # Веб
    HOSTNAME = config.hostname
    WEB_DIR = config.webDir
    
    # Админы
    ADMINS = config.admin
    
    # Настройки бота (можно переопределить через env)
    DEFAULT_PARSE_MODE = os.getenv("DEFAULT_PARSE_MODE", "HTML")
    DEFAULT_NOTIFY = os.getenv("DEFAULT_NOTIFY", "true").lower() == "true"
    DEFAULT_DISABLE_LINK_PREVIEW = os.getenv("DEFAULT_DISABLE_LINK_PREVIEW", "false").lower() == "true"
    AUTO_REQUESTS = os.getenv("AUTO_REQUESTS", "true").lower() == "true"

# Создаем необходимые директории
BotConfig.DATA_DIR.mkdir(exist_ok=True)
BotConfig.WATERMARKS_DIR.mkdir(exist_ok=True)
BotConfig.TEMP_DIR.mkdir(exist_ok=True)

# ============= Загрузка водяных знаков из params.py =============
WATERMARKS = []
for wm in config.watermark:
    wm_entry = {
        "text": wm["text"],
        "path": wm["path"],
        "callback_data": wm["callback_data"],
        "active": True
    }
    WATERMARKS.append(wm_entry)

# Загрузка позиций из params.py
POSITIONS = []
for row in config.inline:
    for btn in row:
        POSITIONS.append({
            "text": btn["text"],
            "callback_data": btn["callback_data"]
        })

# Варианты кадрирования для аватара
CROP_OPTIONS = [
    {"text": "✅ Да, кадрировать для аватара", "callback_data": "crop_yes", "crop": True},
    {"text": "❌ Нет, оставить как есть", "callback_data": "crop_no", "crop": False},
]

# Кнопки для отмены
CANCEL_BUTTON = {"text": "❌ Отменить", "callback_data": "cancel"}

# Кнопки для повторной обработки
REPROCESS_BUTTON = {"text": "🔄 Обработать другой файл", "callback_data": "reprocess"}


# ============= Вспомогательные функции =============
def get_chat_dir(chat_id: int) -> Path:
    """Получает директорию для чата"""
    chat_dir = BotConfig.DATA_DIR / str(chat_id)
    chat_dir.mkdir(exist_ok=True)
    return chat_dir

def get_user_id(message: Message) -> int:
    """Получает ID пользователя из сообщения"""
    if hasattr(message, 'from_user') and message.from_user:
        if hasattr(message.from_user, 'user_id'):
            return message.from_user.user_id
        elif hasattr(message.from_user, 'id'):
            return message.from_user.id
    return 0

def get_chat_id(message: Message) -> int:
    """Получает ID чата из сообщения"""
    if hasattr(message, 'chat') and message.chat:
        if hasattr(message.chat, 'chat_id'):
            return message.chat.chat_id
        elif hasattr(message.chat, 'id'):
            return message.chat.id
    return 0

def get_message_id(message: Message) -> str:
    """Получает ID сообщения"""
    if hasattr(message, 'message_id'):
        return str(message.message_id)
    elif hasattr(message, 'id'):
        return str(message.id)
    elif hasattr(message, 'message') and hasattr(message.message, 'body'):
        if hasattr(message.message.body, 'mid'):
            return message.message.body.mid
    return str(uuid.uuid4())

def get_watermark_by_callback(callback_data: str) -> Optional[dict]:
    """Получает водяной знак по callback_data"""
    for wm in WATERMARKS:
        if wm["callback_data"] == callback_data:
            return wm
    return None

def get_position_by_callback(callback_data: str) -> Optional[dict]:
    """Получает позицию по callback_data"""
    for pos in POSITIONS:
        if pos["callback_data"] == callback_data:
            return pos
    return None

def get_crop_option_by_callback(callback_data: str) -> Optional[dict]:
    """Получает опцию кадрирования по callback_data"""
    for opt in CROP_OPTIONS:
        if opt["callback_data"] == callback_data:
            return opt
    return None

def change_filename(filename: str, suffix: str = "_wm") -> str:
    """Изменяет имя файла, добавляя суффикс перед расширением"""
    if not filename:
        return "undefined"
    
    parts = filename.rsplit(".", 1)
    if len(parts) == 2:
        return f"{parts[0]}{suffix}.{parts[1]}"
    else:
        return f"{filename}{suffix}"

def process_image(input_path: Path, output_path: Path, watermark_path: Path, position: str, crop_for_avatar: bool = True) -> bool:
    """Обрабатывает изображение: масштабирует до 1920px, обрезает до квадрата, накладывает водяной знак"""
    try:
        # Открываем изображение и получаем информацию о формате
        with Image.open(input_path) as img_info:
            original_format = img_info.format
            original_size = img_info.size
            logger.info(f"Original image format: {original_format}, size: {original_size}")
        
        # Открываем изображение в режиме RGBA
        with Image.open(input_path).convert("RGBA") as img:
            original_width, original_height = img.size
            
            # ============= МАСШТАБИРОВАНИЕ ЕСЛИ БОЛЬШЕ 1920px =============
            max_dimension = 1920
            if max(original_width, original_height) > max_dimension:
                # Вычисляем коэффициент масштабирования
                if original_width > original_height:
                    ratio = max_dimension / original_width
                else:
                    ratio = max_dimension / original_height
                
                new_width = int(original_width * ratio)
                new_height = int(original_height * ratio)
                
                logger.info(f"Scaling image from {original_width}x{original_height} to {new_width}x{new_height}")
                img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
                logger.info(f"Image scaled successfully")
            
            # ============= КАДРИРОВАНИЕ =============
            if BotConfig.SQUARE and crop_for_avatar:
                width, height = img.size
                
                # Определяем целевой размер квадрата
                if BotConfig.SQUARE_SIZE:
                    target_size = BotConfig.SQUARE_SIZE
                else:
                    target_size = min(width, height)
                
                # Обрезаем до квадрата
                if width > height:
                    # Горизонтальное фото
                    if BotConfig.HORISONTAL_SQUARE == "top":
                        crop_box = (0, 0, height, height)
                    else:  # center
                        crop_box = ((width - height) // 2, 0, (width + height) // 2, height)
                else:
                    # Вертикальное фото
                    if BotConfig.VERTICAL_SQUARE == "top":
                        crop_box = (0, 0, width, width)
                    else:  # center
                        crop_box = (0, (height - width) // 2, width, (height + width) // 2)
                
                img = img.crop(crop_box)
                
                # Изменяем размер до target_size если нужно
                if img.size != (target_size, target_size):
                    img = img.resize((target_size, target_size), Image.Resampling.LANCZOS)
                
                logger.info(f"Image cropped to square: {img.size}")
            
            final_width, final_height = img.size
            logger.info(f"Final image size before watermark: {final_width}x{final_height}")
            
            # ============= НАЛОЖЕНИЕ ВОДЯНОГО ЗНАКА =============
            with Image.open(watermark_path).convert("RGBA") as watermark:
                wm_width, wm_height = watermark.size
                logger.info(f"Watermark size: {wm_width}x{wm_height}")
                
                # Вычисляем отступы
                left = BotConfig.MIN_LEFT
                right = BotConfig.MIN_RIGHT
                top = BotConfig.MIN_TOP
                bottom = BotConfig.MIN_BOTTOM
                
                if BotConfig.MARGIN_LEFT > 0:
                    left = int((final_width / 100) * BotConfig.MARGIN_LEFT)
                if BotConfig.MARGIN_RIGHT > 0:
                    right = int((final_width / 100) * BotConfig.MARGIN_RIGHT)
                if BotConfig.MARGIN_TOP > 0:
                    top = int((final_height / 100) * BotConfig.MARGIN_TOP)
                if BotConfig.MARGIN_BOTTOM > 0:
                    bottom = int((final_height / 100) * BotConfig.MARGIN_BOTTOM)
                
                left = max(left, BotConfig.MIN_LEFT)
                right = max(right, BotConfig.MIN_RIGHT)
                top = max(top, BotConfig.MIN_TOP)
                bottom = max(bottom, BotConfig.MIN_BOTTOM)
                
                # Позиционирование
                if position == "LEFT+UP":
                    x, y = left, top
                elif position == "RIGHT+UP":
                    x = final_width - wm_width - right
                    y = top
                elif position == "LEFT+DOWN":
                    x = left
                    y = final_height - wm_height - bottom
                elif position == "RIGHT+DOWN":
                    x = final_width - wm_width - right
                    y = final_height - wm_height - bottom
                else:  # CENTER
                    x = (final_width - wm_width) // 2
                    y = (final_height - wm_height) // 2
                
                # Если водяной знак выходит за границы, корректируем позицию
                if x < 0:
                    x = 0
                    logger.warning("Watermark exceeds left edge, adjusted")
                if y < 0:
                    y = 0
                    logger.warning("Watermark exceeds top edge, adjusted")
                if x + wm_width > final_width:
                    x = final_width - wm_width
                    logger.warning("Watermark exceeds right edge, adjusted")
                if y + wm_height > final_height:
                    y = final_height - wm_height
                    logger.warning("Watermark exceeds bottom edge, adjusted")
                
                logger.info(f"Watermark placed at ({x}, {y})")
                
                # Накладываем водяной знак
                img.paste(watermark, (x, y), watermark)
            
            # ============= СОХРАНЕНИЕ =============
            # Сохраняем в исходном формате с максимальным качеством
            save_format = original_format.upper() if original_format else 'PNG'
            if save_format == 'JPG':
                save_format = 'JPEG'
            
            # Определяем расширение
            if save_format == 'JPEG':
                output_path = output_path.with_suffix('.jpg')
            elif save_format == 'PNG':
                output_path = output_path.with_suffix('.png')
            else:
                save_format = 'PNG'
                output_path = output_path.with_suffix('.png')
            
            logger.info(f"Saving as {save_format} to {output_path}")
            
            # Сохраняем с максимальным качеством 100%
            if save_format == 'JPEG':
                rgb_img = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'RGBA':
                    rgb_img.paste(img, mask=img.split()[3])
                else:
                    rgb_img.paste(img)
                # quality=100 для максимального качества
                rgb_img.save(output_path, format='JPEG', quality=100, optimize=False, subsampling=0)
            else:
                # PNG без сжатия
                img.save(output_path, format='PNG', optimize=False, compress_level=0)
            
            logger.info(f"Image saved successfully: {output_path}")
            return True
            
    except Exception as e:
        logger.error(f"Error processing image: {e}")
        import traceback
        traceback.print_exc()
        return False
    
        
def process_video(input_path: Path, output_path: Path, watermark_path: Path, position: str) -> bool:
    """Обрабатывает видео: накладывает водяной знак"""
    if not MOVIEPY_AVAILABLE:
        logger.warning("MoviePy not available, skipping video processing")
        return False
    
    try:
        # Загружаем видео
        video = VideoFileClip(str(input_path))
        
        # Загружаем водяной знак
        watermark = ImageClip(str(watermark_path))
        
        # Изменяем размер водяного знака (15% от ширины видео)
        try:
            # Пробуем новый API
            watermark = watermark.resized(width=video.w * 0.15)
        except AttributeError:
            try:
                # Пробуем старый API
                watermark = watermark.resize(width=video.w * 0.15)
            except Exception as resize_error:
                logger.warning(f"Resize with width failed: {resize_error}")
                # Если не работает с шириной, пробуем с масштабом
                try:
                    watermark = watermark.resized(scale=0.15)
                except:
                    watermark = watermark.resize(scale=0.15)
        
        # Устанавливаем длительность
        watermark = watermark.with_duration(video.duration)
        
        # Устанавливаем позицию
        if position == "LEFT+UP":
            watermark = watermark.with_position((10, 10))
        elif position == "RIGHT+UP":
            watermark = watermark.with_position((video.w - watermark.w - 10, 10))
        elif position == "LEFT+DOWN":
            watermark = watermark.with_position((10, video.h - watermark.h - 10))
        elif position == "RIGHT+DOWN":
            watermark = watermark.with_position((video.w - watermark.w - 10, video.h - watermark.h - 10))
        else:
            watermark = watermark.with_position(('center', 'center'))
        
        # Композируем видео
        final = CompositeVideoClip([video, watermark])
        
        # Сохраняем результат
        output_path = output_path.with_suffix('.mp4')
        
        # Пробуем разные варианты write_videofile
        write_success = False
        
        # Вариант 1: минимальные параметры
        try:
            final.write_videofile(str(output_path), codec='libx264', audio_codec='aac')
            write_success = True
            logger.info("Video saved with codec params")
        except Exception as e1:
            logger.warning(f"Write with codec params failed: {e1}")
            
            # Вариант 2: без audio_codec
            try:
                final.write_videofile(str(output_path), codec='libx264')
                write_success = True
                logger.info("Video saved with codec only")
            except Exception as e2:
                logger.warning(f"Write with codec only failed: {e2}")
                
                # Вариант 3: только путь
                try:
                    final.write_videofile(str(output_path))
                    write_success = True
                    logger.info("Video saved with default params")
                except Exception as e3:
                    logger.error(f"All write attempts failed: {e3}")
                    return False
        
        if not write_success:
            logger.error("Failed to write video file")
            return False
        
        # Закрываем клипы
        video.close()
        watermark.close()
        final.close()
        
        logger.info(f"Video saved to {output_path}")
        return True
        
    except Exception as e:
        logger.error(f"Error processing video: {e}")
        import traceback
        traceback.print_exc()
        return False

def save_message_data(message_id: str, data: dict):
    """Сохраняет данные сообщения"""
    file_path = BotConfig.DATA_DIR / message_id
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_message_data(message_id: str) -> Optional[dict]:
    """Загружает данные сообщения"""
    file_path = BotConfig.DATA_DIR / message_id
    if file_path.exists():
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None

def delete_message_data(message_id: str):
    """Удаляет данные сообщения"""
    file_path = BotConfig.DATA_DIR / message_id
    if file_path.exists():
        file_path.unlink()

def detect_file_type_by_content(file_path: Path) -> tuple:
    """Определяет тип файла по его содержимому"""
    try:
        # Используем filetype для определения MIME типа
        kind = filetype.guess(str(file_path))
        
        if kind is None:
            logger.warning(f"Could not detect file type for {file_path}")
            return None, 'application/octet-stream', f"file_{uuid.uuid4().hex}"
        
        mime_type = kind.mime
        extension = kind.extension
        
        logger.info(f"Detected file type: MIME={mime_type}, extension={extension}")
        
        # Определяем тип для нашего бота
        if mime_type.startswith('image/'):
            # Генерируем имя файла с правильным расширением
            file_name = f"image_{uuid.uuid4().hex}.{extension}"
            return 'image', mime_type, file_name
        elif mime_type.startswith('video/'):
            file_name = f"video_{uuid.uuid4().hex}.{extension}"
            return 'video', mime_type, file_name
        else:
            # Неподдерживаемый тип
            logger.warning(f"Unsupported file type: {mime_type}")
            return None, mime_type, f"file_{uuid.uuid4().hex}.{extension}"
            
    except Exception as e:
        logger.error(f"Error detecting file type: {e}")
        return None, 'application/octet-stream', f"file_{uuid.uuid4().hex}"
    
    
async def get_attachments_from_message(message: Message) -> List[dict]:
    """Извлекает вложения из сообщения (асинхронная версия)"""
    attachments = []
    
    if hasattr(message, 'message') and message.message:
        if hasattr(message.message, 'body') and message.message.body:
            if hasattr(message.message.body, 'attachments') and message.message.body.attachments:
                for att in message.message.body.attachments:
                    logger.info(f"Found attachment: type={att.type if hasattr(att, 'type') else 'unknown'}")
                    att_type = att.type if hasattr(att, 'type') else None
                    
                    # Обработка изображений
                    if att_type == 'image':
                        if hasattr(att, 'payload') and hasattr(att.payload, 'url'):
                            url = att.payload.url
                            attachments.append({
                                'type': 'image',
                                'url': url,
                                'file_id': getattr(att.payload, 'photo_id', None),
                                'mime_type': 'image/jpeg',
                                'file_name': f"image_{uuid.uuid4().hex}.jpg"
                            })
                    
                    # Обработка видео
                    elif att_type == 'video':
                        if hasattr(att, 'payload') and hasattr(att.payload, 'url'):
                            url = att.payload.url
                            attachments.append({
                                'type': 'video',
                                'url': url,
                                'file_id': getattr(att.payload, 'video_id', None),
                                'mime_type': 'video/mp4',
                                'file_name': f"video_{uuid.uuid4().hex}.mp4"
                            })
                    
                    # Обработка файлов (включая изображения, отправленные как файлы)
                    elif att_type == 'file':
                        if hasattr(att, 'payload') and hasattr(att.payload, 'url'):
                            url = att.payload.url
                            file_name = getattr(att.payload, 'filename', None)
                            mime_type = getattr(att.payload, 'mime_type', None)
                            
                            logger.info(f"File attachment: original_name={file_name}, mime_type={mime_type}")
                            
                            # Если нет имени файла или MIME типа, скачиваем и определяем
                            if not file_name or not mime_type or mime_type == 'application/octet-stream':
                                logger.info("Downloading file to detect type by content...")
                                
                                # Асинхронно скачиваем файл
                                temp_file = await download_file_by_url(url)
                                
                                if temp_file and temp_file.exists():
                                    # Определяем тип по содержимому (синхронная функция)
                                    detected_type, detected_mime, new_file_name = detect_file_type_by_content(temp_file)
                                    
                                    if detected_type:
                                        logger.info(f"Detected file type: {detected_type}, mime: {detected_mime}")
                                        attachments.append({
                                            'type': detected_type,
                                            'url': url,
                                            'file_id': getattr(att.payload, 'file_id', None),
                                            'mime_type': detected_mime,
                                            'file_name': new_file_name,
                                            'temp_file': temp_file
                                        })
                                    else:
                                        logger.warning(f"Could not detect file type, treating as image")
                                        attachments.append({
                                            'type': 'image',
                                            'url': url,
                                            'file_id': getattr(att.payload, 'file_id', None),
                                            'mime_type': 'image/jpeg',
                                            'file_name': f"image_{uuid.uuid4().hex}.jpg",
                                            'temp_file': temp_file
                                        })
                                else:
                                    logger.error("Failed to download file for type detection")
                                    continue
                            else:
                                # Определяем тип по MIME типу
                                detected_type = None
                                if mime_type.startswith('image/'):
                                    detected_type = 'image'
                                elif mime_type.startswith('video/'):
                                    detected_type = 'video'
                                
                                # Если не определили по MIME, пробуем по расширению
                                if not detected_type and file_name and '.' in file_name:
                                    file_ext = file_name.lower().split('.')[-1]
                                    image_extensions = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'tiff']
                                    video_extensions = ['mp4', 'avi', 'mov', 'mkv', 'webm', 'flv', 'wmv']
                                    
                                    if file_ext in image_extensions:
                                        detected_type = 'image'
                                    elif file_ext in video_extensions:
                                        detected_type = 'video'
                                
                                # По умолчанию считаем изображением
                                if not detected_type:
                                    detected_type = 'image'
                                    logger.warning(f"Could not determine type, defaulting to image for {file_name}")
                                
                                attachments.append({
                                    'type': detected_type,
                                    'url': url,
                                    'file_id': getattr(att.payload, 'file_id', None),
                                    'mime_type': mime_type or ('image/jpeg' if detected_type == 'image' else 'video/mp4'),
                                    'file_name': file_name or f"{detected_type}_{uuid.uuid4().hex}.jpg"
                                })
                    
                    # Обработка других типов вложений
                    elif hasattr(att, 'payload') and hasattr(att.payload, 'url'):
                        url = att.payload.url
                        logger.info(f"Unknown attachment type {att_type} with URL: {url}")
                        
                        # Асинхронно скачиваем для определения типа
                        temp_file = await download_file_by_url(url)
                        
                        if temp_file and temp_file.exists():
                            detected_type, detected_mime, new_file_name = detect_file_type_by_content(temp_file)
                            
                            if detected_type:
                                attachments.append({
                                    'type': detected_type,
                                    'url': url,
                                    'mime_type': detected_mime,
                                    'file_name': new_file_name,
                                    'temp_file': temp_file
                                })
                            else:
                                # По умолчанию считаем изображением
                                attachments.append({
                                    'type': 'image',
                                    'url': url,
                                    'mime_type': 'image/jpeg',
                                    'file_name': f"image_{uuid.uuid4().hex}.jpg",
                                    'temp_file': temp_file
                                })
    
    return attachments

async def download_file_by_url(url: str) -> Optional[Path]:
    """Скачивает файл по URL"""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as response:
                if response.status == 200:
                    content = await response.read()
                    temp_file = BotConfig.TEMP_DIR / f"{uuid.uuid4().hex}"
                    with open(temp_file, 'wb') as f:
                        f.write(content)
                    return temp_file
                else:
                    logger.error(f"Failed to download file: {response.status}")
                    return None
                
    except Exception as e:
        logger.error(f"Download error: {e}")
        return None

async def send_watermark_choice(chat_id: int, session_id: str):
    """Отправляет выбор водяного знака с кнопками (каждая на новой строке)"""
    from maxapi.enums.attachment import AttachmentType
    from maxapi.types.attachments import Attachment
    
    text = "🎨 Какой водяной знак наложить?"
    
    # Создаем структуру кнопок вручную
    # Каждая кнопка в отдельном ряду
    buttons = []
    
    # Добавляем каждый водяной знак в отдельный ряд
    for wm in WATERMARKS:
        if wm.get("active", True):
            buttons.append([
                {
                    "type": "callback",
                    "text": wm["text"],
                    "callback_data": wm["callback_data"],
                    "payload": wm["callback_data"]
                }
            ])
    
    # Добавляем кнопку отмены в отдельный ряд
    buttons.append([
        {
            "type": "callback",
            "text": CANCEL_BUTTON["text"],
            "callback_data": CANCEL_BUTTON["callback_data"],
            "payload": CANCEL_BUTTON["callback_data"]
        }
    ])
    
    logger.info(f"Buttons structure: {buttons}")
    
    # Создаем Attachment с правильной структурой
    keyboard_attachment = Attachment(
        type=AttachmentType.INLINE_KEYBOARD,
        payload={"buttons": buttons}
    )
    
    # Отправляем
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[keyboard_attachment]
    )
    
    
def build_position_keyboard() -> InlineKeyboardBuilder:
    """Создает клавиатуру с позициями"""
    builder = InlineKeyboardBuilder()
    
    # Создаем кнопки позиций
    for pos in POSITIONS:
        builder.add({
            "type": "callback",
            "text": pos["text"],
            "callback_data": pos["callback_data"],
            "payload": pos["callback_data"]
        })
    
    # Добавляем кнопку отмены
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Перераспределяем кнопки: по 2 в ряд
    if len(POSITIONS) >= 2:
        builder.adjust(2, *[2] * ((len(POSITIONS) + 1) // 2))
    else:
        builder.adjust(1)
    
    logger.info(f"Built position keyboard with {len(POSITIONS) + 1} buttons")
    return builder


def build_crop_keyboard() -> InlineKeyboardBuilder:
    """Создает клавиатуру с опциями кадрирования"""
    builder = InlineKeyboardBuilder()
    
    # Создаем кнопки кадрирования
    for opt in CROP_OPTIONS:
        builder.add({
            "type": "callback",
            "text": opt["text"],
            "callback_data": opt["callback_data"],
            "payload": opt["callback_data"]
        })
    
    # Добавляем кнопку отмены
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Каждую кнопку в отдельный ряд
    builder.adjust(1, 1, 1)
    
    logger.info(f"Built crop keyboard with {len(CROP_OPTIONS) + 1} buttons")
    return builder

def build_reprocess_keyboard() -> InlineKeyboardBuilder:
    """Создает клавиатуру для повторной обработки"""
    builder = InlineKeyboardBuilder()
    
    builder.add({
        "type": "callback",
        "text": REPROCESS_BUTTON["text"],
        "callback_data": REPROCESS_BUTTON["callback_data"],
        "payload": REPROCESS_BUTTON["callback_data"]  
    })
    
    builder.adjust(1)
    
    logger.info("Built reprocess keyboard with 1 button")
    return builder


# ============= Инициализация бота =============
bot = Bot(
    token=BotConfig.TOKEN,
    parse_mode=ParseMode.HTML,
    notify=BotConfig.DEFAULT_NOTIFY,
    disable_link_preview=BotConfig.DEFAULT_DISABLE_LINK_PREVIEW,
    auto_requests=BotConfig.AUTO_REQUESTS
)
dp = Dispatcher()

# ============= Обработчик callback запросов =============
@dp.message_callback()
async def handle_callback(callback_query, context: Context):
    """Обрабатывает нажатия на инлайн-кнопки"""
    # Получаем данные из callback_query
    if hasattr(callback_query, 'callback') and hasattr(callback_query.callback, 'payload'):
        callback_data = callback_query.callback.payload
    elif hasattr(callback_query, 'data'):
        callback_data = callback_query.data
    else:
        callback_data = callback_query
    
    # Получаем информацию о сообщении и пользователе
    if hasattr(callback_query, 'message') and hasattr(callback_query.message, 'chat'):
        chat_id = callback_query.message.chat.id
        user_id = callback_query.from_user.id
    else:
        chat_id = context.chat_id if hasattr(context, 'chat_id') else None
        user_id = context.user_id if hasattr(context, 'user_id') else None
    
    if not chat_id or not user_id:
        logger.error(f"Cannot get chat_id or user_id from callback: {callback_query}")
        return
    
    logger.info(f"Callback from user {user_id}: {callback_data}")
    
    # Обработка отмены
    if callback_data == "cancel":
        # Ищем активную сессию
        session_files = list(BotConfig.DATA_DIR.glob("*"))
        for session_file in session_files:
            if session_file.is_file():
                try:
                    data = load_message_data(session_file.name)
                    if data and data.get("user_id") == user_id:
                        # Удаляем данные сессии
                        delete_message_data(session_file.name)
                        # Удаляем временные файлы
                        if "file_path" in data:
                            try:
                                Path(data["file_path"]).unlink(missing_ok=True)
                            except:
                                pass
                        if "output_path" in data:
                            try:
                                Path(data["output_path"]).unlink(missing_ok=True)
                            except:
                                pass
                        if "files" in data:
                            for file_data in data["files"]:
                                try:
                                    Path(file_data["file_path"]).unlink(missing_ok=True)
                                except:
                                    pass
                        break
                except Exception as e:
                    logger.error(f"Error loading session: {e}")
        
        await bot.send_message(
            chat_id=chat_id,
            text="❌ Операция отменена. Вы можете отправить новый файл."
        )
        return
    
    # Обработка повторной обработки
    if callback_data == "reprocess":
        await bot.send_message(
            chat_id=chat_id,
            text="📸 Отправьте новое фото или видео для обработки."
        )
        return
    
    # Поиск активной сессии
    active_session = None
    is_album = False
    
    session_files = list(BotConfig.DATA_DIR.glob("*"))
    for session_file in session_files:
        if session_file.is_file():
            try:
                data = load_message_data(session_file.name)
                if data and data.get("user_id") == user_id:
                    step = data.get("step")
                    if step in ["waiting_watermark", "waiting_position", "waiting_crop"]:
                        active_session = data
                        is_album = data.get("is_album", False)
                        logger.info(f"Found active session: {session_file.name} with step={step}")
                        break
            except Exception as e:
                logger.error(f"Error loading {session_file.name}: {e}")
    
    if not active_session:
        await bot.send_message(chat_id, "⚠️ Сессия не найдена. Отправьте файл заново.")
        return
    
    # Обработка выбора водяного знака
    watermark = get_watermark_by_callback(callback_data)
    if watermark:
        active_session["watermark"] = watermark["callback_data"]
        active_session["step"] = "waiting_position"
        save_message_data(active_session["session_id"], active_session)
        
        logger.info(f"Watermark selected: {watermark['text']}")
        
        # Отправляем клавиатуру с позициями
        if is_album:
            total_files = active_session.get("total_files", 0)
            await send_position_choice_for_album(chat_id, active_session["session_id"])
        else:
            await send_position_choice(chat_id, active_session["session_id"])
        return
    
    # Обработка выбора позиции
    position = get_position_by_callback(callback_data)
    if position:
        active_session["position"] = position["callback_data"]
        active_session["step"] = "waiting_crop"
        save_message_data(active_session["session_id"], active_session)
        
        logger.info(f"Position selected: {position['text']}")
        
        # Отправляем клавиатуру с опциями кадрирования
        if is_album:
            await send_crop_choice_for_album(chat_id, active_session["session_id"])
        else:
            await send_crop_choice(chat_id, active_session["session_id"])
        return
    
    # Обработка выбора кадрирования
    crop_option = get_crop_option_by_callback(callback_data)
    if crop_option:
        active_session["crop_for_avatar"] = crop_option["crop"]
        active_session["step"] = "processing"
        save_message_data(active_session["session_id"], active_session)
        
        watermark = get_watermark_by_callback(active_session["watermark"])
        position = get_position_by_callback(active_session["position"])
        
        logger.info(f"Crop option selected: {crop_option['text']}")
        
        crop_text = "кадрированием для аватара" if crop_option["crop"] else "без кадрирования"
        
        if is_album:
            total_files = active_session.get("total_files", 0)
            await bot.send_message(
                chat_id=chat_id,
                text=f"✅ Выбрано для {total_files} файлов:\n"
                     f"Водяной знак: {watermark['text']}\n"
                     f"Расположение: {position['text']}\n"
                     f"Кадрирование: {crop_text}\n\n"
                     f"⏳ Начинаю обработку..."
            )
            asyncio.create_task(process_album(active_session, watermark, position, crop_option["crop"], chat_id))
        else:
            await bot.send_message(
                chat_id=chat_id,
                text=f"✅ Выбран водяной знак {watermark['text']}, расположение {position['text']} и {crop_text}.\n\n⏳ Начинаю обработку..."
            )
            asyncio.create_task(process_file(active_session, watermark, position, crop_option["crop"], chat_id))
        return



async def handle_media_message(chat_id: int, user_id: int, attachments: List[dict]):
    """Обрабатывает медиа-сообщения с поддержкой нескольких файлов"""
    logger.info(f"Handling media message from user {user_id}, found {len(attachments)} attachment(s)")
    
    # Проверяем, является ли это альбомом (несколько вложений в одном сообщении)
    is_album = len(attachments) > 1
    
    if is_album:
        logger.info(f"Detected album with {len(attachments)} files")
        
        # Создаем общую сессию для всех файлов
        session_id = str(uuid.uuid4())
        saved_files = []
        
        # Обрабатываем все файлы из альбома
        for idx, att in enumerate(attachments):
            if 'url' not in att:
                logger.warning(f"Attachment {idx} has no URL, skipping")
                continue
            
            # Если уже есть временный файл, используем его
            if 'temp_file' in att and att['temp_file']:
                file_path = att['temp_file']
                logger.info(f"Using pre-downloaded file: {file_path}")
            else:
                # Скачиваем файл
                file_path = await download_file_by_url(att['url'])
                if not file_path:
                    logger.error(f"Failed to download attachment {idx}")
                    await bot.send_message(chat_id, f"❌ Ошибка при загрузке файла {idx + 1}")
                    continue
            
            file_name = att.get('file_name', f"file_{uuid.uuid4().hex}")
            chat_dir = get_chat_dir(user_id)
            final_path = chat_dir / file_name
            file_path.rename(final_path)
            
            logger.info(f"File {idx + 1} saved to: {final_path}")
            
            # Сохраняем информацию о файле
            saved_files.append({
                "file_path": str(final_path),
                "output_path": str(chat_dir / change_filename(file_name)),
                "mime_type": att['mime_type'],
                "file_name": file_name,
                "original_url": att['url'],
                "index": idx + 1
            })
        
        if not saved_files:
            await bot.send_message(chat_id, "❌ Не удалось сохранить ни одного файла")
            return
        
        # Сохраняем данные альбома
        album_data = {
            "session_id": session_id,
            "chat_id": chat_id,
            "user_id": user_id,
            "is_album": True,
            "files": saved_files,
            "total_files": len(saved_files),
            "step": "waiting_watermark"
        }
        save_message_data(session_id, album_data)
        
        # Отправляем выбор водяного знака с кнопками
        await send_watermark_choice_for_album(chat_id, session_id, len(saved_files))
        
    else:
        # Обработка одиночного файла
        for att in attachments:
            if 'url' not in att:
                continue
            
            # Если уже есть временный файл, используем его
            if 'temp_file' in att and att['temp_file']:
                file_path = att['temp_file']
                logger.info(f"Using pre-downloaded file: {file_path}")
            else:
                file_path = await download_file_by_url(att['url'])
                if not file_path:
                    await bot.send_message(chat_id, "❌ Ошибка при загрузке файла")
                    return
            
            file_name = att.get('file_name', f"file_{uuid.uuid4().hex}")
            
            chat_dir = get_chat_dir(user_id)
            final_path = chat_dir / file_name
            file_path.rename(final_path)
            
            logger.info(f"File saved to: {final_path}")
            
            session_id = str(uuid.uuid4())
            
            message_data = {
                "session_id": session_id,
                "chat_id": chat_id,
                "user_id": user_id,
                "file_path": str(final_path),
                "output_path": str(chat_dir / change_filename(file_name)),
                "mime_type": att['mime_type'],
                "file_name": file_name,
                "step": "waiting_watermark",
                "is_album": False
            }
            save_message_data(session_id, message_data)
            
            await send_watermark_choice(chat_id, session_id)
            break

async def send_position_choice(chat_id: int, session_id: str):
    """Отправляет выбор позиции с кнопками"""
    from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
    
    text = "📍 Где разместить водяной знак?"
    
    # Создаем builder
    builder = InlineKeyboardBuilder()
    
    # Добавляем кнопки позиций с payload
    for pos in POSITIONS:
        builder.add({
            "type": "callback",
            "text": pos["text"],
            "callback_data": pos["callback_data"],
            "payload": pos["callback_data"]  # Добавляем payload
        })
    
    # Добавляем кнопку отмены с payload
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Настраиваем расположение: по 2 кнопки в ряд
    total_buttons = len(POSITIONS) + 1
    if total_buttons >= 2:
        sizes = [2]  # первый ряд с 2 кнопками
        remaining = total_buttons - 2
        if remaining > 0:
            sizes.extend([1] * remaining)
    else:
        sizes = [1]
    
    builder.adjust(*sizes)
    
    # Получаем attachment
    attachment = builder.as_markup()
    
    # Отправляем
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[attachment]
    )


async def send_crop_choice(chat_id: int, session_id: str):
    """Отправляет выбор кадрирования с кнопками"""
    from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
    
    text = "👤 Требуется ли оптимизировать результат для аватарки?\n\nКадрирование сделает фото квадратным, что идеально подходит для аватаров в социальных сетях."
    
    # Создаем builder
    builder = InlineKeyboardBuilder()
    
    # Добавляем кнопки кадрирования с payload
    for opt in CROP_OPTIONS:
        builder.add({
            "type": "callback",
            "text": opt["text"],
            "callback_data": opt["callback_data"],
            "payload": opt["callback_data"]  # Добавляем payload
        })
    
    # Добавляем кнопку отмены с payload
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Каждую кнопку в отдельный ряд
    builder.adjust(1, 1, 1)
    
    # Получаем attachment
    attachment = builder.as_markup()
    
    # Отправляем
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[attachment]
    )

async def send_position_choice_for_album(chat_id: int, session_id: str):
    """Отправляет выбор позиции для альбома с кнопками"""
    from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
    
    text = "📍 Выберите расположение водяного знака для всех файлов:"
    
    # Создаем builder
    builder = InlineKeyboardBuilder()
    
    # Добавляем кнопки позиций с payload
    for pos in POSITIONS:
        builder.add({
            "type": "callback",
            "text": pos["text"],
            "callback_data": pos["callback_data"],
            "payload": pos["callback_data"]
        })
    
    # Добавляем кнопку отмены с payload
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Настраиваем расположение: по 2 кнопки в ряд
    total_buttons = len(POSITIONS) + 1
    if total_buttons >= 2:
        sizes = [2]
        remaining = total_buttons - 2
        if remaining > 0:
            sizes.extend([1] * remaining)
    else:
        sizes = [1]
    
    builder.adjust(*sizes)
    
    # Получаем attachment
    attachment = builder.as_markup()
    
    # Отправляем
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[attachment]
    )
    
    
async def send_crop_choice_for_album(chat_id: int, session_id: str):
    """Отправляет вопрос о кадрировании для альбома с кнопками"""
    from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
    
    text = "👤 Требуется ли оптимизировать результаты для аватарки?\n\nКадрирование сделает все фото квадратными, что идеально подходит для аватаров.\n\nНе работает для видео."
    
    # Создаем builder
    builder = InlineKeyboardBuilder()
    
    # Добавляем кнопки кадрирования с payload
    for opt in CROP_OPTIONS:
        builder.add({
            "type": "callback",
            "text": opt["text"],
            "callback_data": opt["callback_data"],
            "payload": opt["callback_data"]
        })
    
    # Добавляем кнопку отмены с payload
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Каждую кнопку в отдельный ряд
    builder.adjust(1, 1, 1)
    
    # Получаем attachment
    attachment = builder.as_markup()
    
    # Отправляем
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[attachment]
    )
    
async def send_watermark_choice_for_album(chat_id: int, session_id: str, total_files: int):
    """Отправляет выбор водяного знака для альбома с кнопками"""
    from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
    
    text = f"🎨 У вас альбом из {total_files} файлов!\n\nВыберите водяной знак, который будет применен ко всем файлам:"
    
    # Создаем builder
    builder = InlineKeyboardBuilder()
    
    # Добавляем кнопки водяных знаков с payload
    for wm in WATERMARKS:
        if wm.get("active", True):
            builder.add({
                "type": "callback",
                "text": wm["text"],
                "callback_data": wm["callback_data"],
                "payload": wm["callback_data"]
            })
    
    # Добавляем кнопку отмены с payload
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]
    })
    
    # Настраиваем расположение
    total_buttons = len(WATERMARKS) + 1
    if total_buttons >= 2:
        sizes = [1]
        remaining = total_buttons - 2
        if remaining > 0:
            sizes.extend([1] * remaining)
    else:
        sizes = [1]
    
    builder.adjust(*sizes)
    
    # Получаем attachment
    attachment = builder.as_markup()
    
    logger.info(f"Sending album watermark choice to chat {chat_id}")
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[attachment]
    )

async def send_watermark_choice(chat_id: int, session_id: str):
    """Отправляет выбор водяного знака с кнопками"""
    from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
    
    text = "🎨 Какой водяной знак наложить?"
    
    # Создаем builder
    builder = InlineKeyboardBuilder()
    
    # Добавляем кнопки водяных знаков с payload
    for wm in WATERMARKS:
        if wm.get("active", True):
            builder.add({
                "type": "callback",
                "text": wm["text"],
                "callback_data": wm["callback_data"],
                "payload": wm["callback_data"]  # Добавляем payload
            })
    
    # Добавляем кнопку отмены с payload
    builder.add({
        "type": "callback",
        "text": CANCEL_BUTTON["text"],
        "callback_data": CANCEL_BUTTON["callback_data"],
        "payload": CANCEL_BUTTON["callback_data"]  # Добавляем payload
    })
    
    # Настраиваем расположение
    total_buttons = len(WATERMARKS) + 1
    if total_buttons >= 2:
        sizes = [1]  # первый ряд с 2 кнопками
        remaining = total_buttons - 2
        if remaining > 0:
            sizes.extend([1] * remaining)
    else:
        sizes = [1]
    
    builder.adjust(*sizes)
    
    # Получаем attachment
    attachment = builder.as_markup()
    
    # Логируем для отладки
    logger.info(f"Attachment payload: {attachment.payload}")
    
    # Отправляем
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        attachments=[attachment]
    )

async def process_album(data: dict, watermark: dict, position: dict, crop_for_avatar: bool, chat_id: int):
    """Обрабатывает альбом из нескольких фотографий"""
    try:
        files = data.get("files", [])
        total_files = len(files)
        
        logger.info(f"Processing album with {total_files} files")
        
        # Показываем, что бот обрабатывает
        try:
            await bot.send_action(chat_id, SenderAction.TYPING_ON)
        except:
            pass
        
        processed_files = []
        failed_files = []
        
        # Обрабатываем каждый файл
        for i, file_data in enumerate(files, 1):
            try:
                file_path = Path(file_data["file_path"])
                output_path = Path(file_data["output_path"])
                watermark_path = BotConfig.WATERMARKS_DIR / watermark["path"]
                mime_type = file_data.get("mime_type", "")
                
                logger.info(f"Processing file {i}/{total_files}: {file_path.name}")
                
                if not watermark_path.exists():
                    failed_files.append((i, f"Водяной знак {watermark['path']} не найден"))
                    continue
                
                success = False
                
                if mime_type.startswith("image/"):
                    logger.info(f"Processing image {i}/{total_files}...")
                    success = process_image(file_path, output_path, watermark_path, position["callback_data"], crop_for_avatar)
                elif mime_type.startswith("video/"):
                    logger.info(f"Processing video {i}/{total_files}...")
                    success = process_video(file_path, output_path, watermark_path, position["callback_data"])
                else:
                    failed_files.append((i, f"Неподдерживаемый тип файла: {mime_type}"))
                    continue
                
                if not success:
                    failed_files.append((i, "Ошибка при обработке файла"))
                    continue
                
                final_output = output_path.with_suffix('.png' if mime_type.startswith('image/') else '.mp4')
                
                if final_output.exists():
                    processed_files.append({
                        "index": i,
                        "path": final_output,
                        "mime_type": mime_type,
                        "name": file_data.get("file_name", f"file_{i}")
                    })
                    logger.info(f"Successfully processed file {i}/{total_files}")
                else:
                    failed_files.append((i, "Выходной файл не создан"))
                    
            except Exception as e:
                logger.error(f"Error processing file {i}: {e}")
                failed_files.append((i, str(e)))
        
        # Отправляем результаты
        await send_album_results(chat_id, processed_files, failed_files, total_files, crop_for_avatar)
        
        # Очищаем временные файлы
        cleanup_album_files(files, processed_files)
        
        # Удаляем данные сессии
        delete_message_data(data["session_id"])
        
        logger.info(f"Album processing completed: {len(processed_files)}/{total_files} successful")
        
    except Exception as e:
        logger.error(f"Error processing album: {e}", exc_info=True)
        try:
            await bot.send_message(chat_id, "❌ Произошла ошибка при обработке альбома")
        except Exception as send_error:
            logger.error(f"Error sending error message: {send_error}")

async def send_album_results(chat_id: int, processed_files: List[Dict], failed_files: List[tuple], total_files: int, crop_for_avatar: bool):
    """Отправляет результаты обработки альбома"""
    
    # Отправляем успешно обработанные файлы
    if processed_files:
        crop_text = " с кадрированием для аватарки" if crop_for_avatar else ""
        
        # Отправляем информационное сообщение
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=f"✅ Обработано {len(processed_files)} из {total_files} файлов{crop_text}!\n\nОтправляю результаты..."
            )
            await asyncio.sleep(0.5)
        except Exception as e:
            logger.error(f"Error sending info message: {e}")
        
        # Отправляем файлы по одному
        for processed_file in processed_files:
            try:
                file_path = processed_file["path"]
                
                # Создаем InputMedia для отправки
                input_media = InputMedia(str(file_path))
                
                # Отправляем файл с текстом
                await bot.send_message(
                    chat_id=chat_id,
                    text=f"Файл {processed_file['index']} из {total_files}",
                    attachments=[input_media]
                )
                
                logger.info(f"Sent file {processed_file['index']}/{total_files}")
                await asyncio.sleep(1)  # Задержка между отправками
                
            except Exception as e:
                logger.error(f"Error sending file {processed_file['index']}: {e}")
                await bot.send_message(
                    chat_id,
                    f"❌ Не удалось отправить файл {processed_file['index']}"
                )
        
        # Отправляем кнопку для повторной обработки
        reprocess_keyboard = build_reprocess_keyboard()
        await bot.send_message(
            chat_id=chat_id,
            text="✅ Готово! Хотите обработать еще одно фото или видео?",
            attachments=[reprocess_keyboard.as_markup()]
        )
    
    # Сообщаем о неудачных файлах
    if failed_files:
        failed_text = "❌ Не удалось обработать фотографии:\n"
        for file_index, error in failed_files:
            failed_text += f"{file_index}. {error}\n"
        
        if len(failed_text) > 4000:
            failed_text = failed_text[:3500] + "\n... (список обрезан)"
        
        try:
            if failed_text and failed_text.strip():
                await bot.send_message(chat_id, failed_text)
        except Exception as e:
            logger.error(f"Error sending failed files message: {e}")
            
            
            
def cleanup_album_files(files: List[Dict], processed_files: List[Dict]):
    """Очищает временные файлы после обработки альбома"""
    # Удаляем исходные файлы
    for file_data in files:
        try:
            file_path = Path(file_data["file_path"])
            if file_path.exists():
                file_path.unlink()
                logger.debug(f"Deleted source file: {file_path}")
        except Exception as e:
            logger.error(f"Error deleting source file {file_data.get('file_path')}: {e}")
    
    # Удаляем обработанные файлы
    for processed_file in processed_files:
        try:
            if processed_file["path"].exists():
                processed_file["path"].unlink()
                logger.debug(f"Deleted output file: {processed_file['path']}")
        except Exception as e:
            logger.error(f"Error deleting output file {processed_file['path']}: {e}")

async def process_file(data: dict, watermark: dict, position: dict, crop_for_avatar: bool, chat_id: int):
    """Обрабатывает одиночный файл"""
    try:
        file_path = Path(data["file_path"])
        output_path = Path(data["output_path"])
        watermark_path = BotConfig.WATERMARKS_DIR / watermark["path"]
        
        logger.info(f"Watermark path: {watermark_path}")
        logger.info(f"Watermark exists: {watermark_path.exists()}")
        logger.info(f"Crop for avatar: {crop_for_avatar}")
        
        if not watermark_path.exists():
            error_msg = f"Ошибка: файл водяного знака {watermark['path']} не найден"
            logger.error(error_msg)
            await bot.send_message(chat_id, error_msg)
            return
        
        logger.info(f"Processing file: {file_path}")
        
        try:
            await bot.send_action(chat_id, SenderAction.TYPING_ON)
        except:
            pass
        
        mime_type = data.get("mime_type", "")
        success = False
        
        if mime_type.startswith("image/"):
            logger.info("Processing image...")
            success = process_image(file_path, output_path, watermark_path, position["callback_data"], crop_for_avatar)
        elif mime_type.startswith("video/"):
            logger.info("Processing video...")
            success = process_video(file_path, output_path, watermark_path, position["callback_data"])
        
        if not success:
            error_msg = "Во время выполнения операции произошла ошибка"
            logger.error(error_msg)
            await bot.send_message(chat_id, error_msg)
            return
        
        # Определяем итоговый файл
        possible_extensions = ['.png', '.jpg', '.jpeg', '.webp', '.mp4']
        final_output = None
        
        for ext in possible_extensions:
            test_path = output_path.with_suffix(ext)
            if test_path.exists():
                final_output = test_path
                logger.info(f"Found output file: {final_output}")
                break
        
        if final_output is None:
            final_output = output_path.with_suffix('.jpg')
            if not final_output.exists():
                logger.error(f"Output file not found: {final_output}")
                error_msg = "Не удалось найти обработанный файл"
                await bot.send_message(chat_id, error_msg)
                return
        
        logger.info(f"Output file exists: {final_output.exists()} at {final_output}")
        
        if final_output.exists():
            crop_text = " с кадрированием для аватарки" if crop_for_avatar else ""
            
            # Создаем InputMedia для отправки файла
            input_media = InputMedia(str(final_output))
            
            # Отправляем файл
            await bot.send_message(
                chat_id=chat_id,
                text=f"Ваш файл{crop_text} с водяным знаком готов!",
                attachments=[input_media]
            )
            logger.info("File sent successfully")
            
            # Отправляем кнопку для повторной обработки
            reprocess_keyboard = build_reprocess_keyboard()
            await bot.send_message(
                chat_id=chat_id,
                text="✅ Готово! Хотите обработать еще одно фото или видео?",
                attachments=[reprocess_keyboard.as_markup()]
            )
        
        # Удаляем временные файлы
        try:
            if file_path.exists():
                file_path.unlink()
            if final_output and final_output.exists():
                final_output.unlink()
        except Exception as e:
            logger.error(f"Error deleting temp files: {e}")
        
        delete_message_data(data["session_id"])
        
    except Exception as e:
        logger.error(f"Error processing file: {e}", exc_info=True)
        try:
            await bot.send_message(chat_id, "❌ Ошибка при обработке файла")
        except Exception as send_error:
            logger.error(f"Error sending error message: {send_error}")
            
            
@dp.bot_started()
async def handle_bot_started(event, context: Context):
    """Обработчик нажатия кнопки 'Начать' в интерфейсе бота Max"""
    
    # Получаем информацию о чате и пользователе из события
    chat_id = None
    user_id = None
    
    if hasattr(event, 'chat') and event.chat:
        chat_id = event.chat.chat_id if hasattr(event.chat, 'chat_id') else getattr(event.chat, 'id', None)
    
    if hasattr(event, 'user') and event.user:
        user_id = event.user.user_id if hasattr(event.user, 'user_id') else getattr(event.user, 'id', None)
    
    # Если не удалось получить из event, пробуем из context
    if not chat_id and hasattr(context, 'chat_id'):
        chat_id = context.chat_id
    if not user_id and hasattr(context, 'user_id'):
        user_id = context.user_id
    
    logger.info(f"Bot started button clicked - user: {user_id}, chat: {chat_id}")
    
    welcome_text = (
        "👋 Здравствуйте! Я бот для наложения водяных знаков.\n\n"
        "📸 Отправьте мне фото или видео, и я наложу на него выбранный вами водяной знак.\n\n"
        "✨ Доступные водяные знаки:\n"
    )
    
    # Добавляем список доступных водяных знаков
    for wm in WATERMARKS:
        if wm.get("active", True):
            welcome_text += f"  • {wm['text']}\n"
    
    welcome_text += "\n💡 Просто отправьте мне фото или видео!"
    
    try:
        if chat_id:
            await bot.send_message(chat_id=chat_id, text=welcome_text)
            logger.info(f"Welcome message sent to chat {chat_id}")
        else:
            logger.error("Cannot send welcome message: chat_id is None")
    except Exception as e:
        logger.error(f"Error sending welcome message: {e}")

# Обработчик команды /start (для текстового ввода, если пользователь введет команду вручную)
@dp.message_created(Command("start"))
async def start_command(message: Message, context: Context):
    """Обработчик текстовой команды /start"""
    chat_id = get_chat_id(message)
    user_id = get_user_id(message)
    
    logger.info(f"Start command from user {user_id} in chat {chat_id}")
    
    welcome_text = (
        "👋 Здравствуйте! Я бот для наложения водяных знаков.\n\n"
        "📸 Отправьте мне фото или видео, и я наложу на него выбранный вами водяной знак.\n\n"
        "✨ Доступные водяные знаки:\n"
    )
    
    for wm in WATERMARKS:
        if wm.get("active", True):
            welcome_text += f"  • {wm['text']}\n"
    
    welcome_text += "\n💡 Просто отправьте мне фото или видео!"
    
    try:
        await bot.send_message(chat_id=chat_id, text=welcome_text)
        logger.info(f"Welcome message sent to {chat_id}")
    except Exception as e:
        logger.error(f"Error sending welcome message: {e}")
        
@dp.message_created()
async def handle_all_messages(message: Message, context: Context):
    """Единый обработчик всех сообщений"""
    chat_id = get_chat_id(message)
    user_id = get_user_id(message)
    
    logger.info(f"=== Processing message from user {user_id} in chat {chat_id} ===")
    
    text = ""
    if hasattr(message, 'message') and hasattr(message.message, 'body'):
        if hasattr(message.message.body, 'text'):
            text = message.message.body.text or ""
            if text:
                logger.info(f"Text content: '{text}'")
    
    # Получаем вложения (асинхронно)
    attachments = await get_attachments_from_message(message)
    
    if attachments:
        logger.info(f"Found {len(attachments)} attachment(s)")
        await handle_media_message(chat_id, user_id, attachments)
        return
    
    if text and text.strip():
        # Проверяем, не является ли текст командой (на случай, если фильтр не сработал)
        if text.startswith('/'):
            logger.info(f"Ignoring command: '{text}' (should be handled by command handler)")
            return
        
        # Игнорируем обычные текстовые сообщения
        logger.info(f"Ignoring text message: '{text}'")
        # Опционально: отправляем подсказку
        await bot.send_message(
            chat_id=chat_id,
            text="📸 Отправьте мне фото или видео для наложения водяного знака.\n\nИли нажмите /start для справки."
        )
        return
    
    logger.info("No content to process")

def detect_file_type_by_content(file_path: Path) -> tuple:
    """Определяет тип файла по его содержимому (синхронная версия)"""
    try:
        # Используем filetype для определения MIME типа
        kind = filetype.guess(str(file_path))
        
        if kind is None:
            logger.warning(f"Could not detect file type for {file_path}")
            return None, 'application/octet-stream', f"file_{uuid.uuid4().hex}"
        
        mime_type = kind.mime
        extension = kind.extension
        
        logger.info(f"Detected file type: MIME={mime_type}, extension={extension}")
        
        # Определяем тип для нашего бота
        if mime_type.startswith('image/'):
            file_name = f"image_{uuid.uuid4().hex}.{extension}"
            return 'image', mime_type, file_name
        elif mime_type.startswith('video/'):
            file_name = f"video_{uuid.uuid4().hex}.{extension}"
            return 'video', mime_type, file_name
        else:
            logger.warning(f"Unsupported file type: {mime_type}")
            return None, mime_type, f"file_{uuid.uuid4().hex}.{extension}"
            
    except Exception as e:
        logger.error(f"Error detecting file type: {e}")
        return None, 'application/octet-stream', f"file_{uuid.uuid4().hex}"
    
            
async def main():
    """Главная функция"""
    logger.info("=" * 50)
    logger.info("Watermark Bot v1.0 (Python)")
    logger.info(f"Watermarks: {len(WATERMARKS)}")
    for wm in WATERMARKS:
        logger.info(f"  • {wm['text']}")
    
    for wm in WATERMARKS:
        wm_path = BotConfig.WATERMARKS_DIR / wm["path"]
        if wm_path.exists():
            logger.info(f"  ✓ {wm['path']} exists")
        else:
            logger.warning(f"  ✗ {wm['path']} NOT found")
    
    if MOVIEPY_AVAILABLE:
        logger.info("Video processing: ENABLED")
    else:
        logger.warning("Video processing: DISABLED")
    
    logger.info(f"Max file size: {BotConfig.MAX_FILE_SIZE_MB} MB")
    logger.info(f"Crop for avatar: {'Enabled' if BotConfig.SQUARE else 'Disabled'}")
    logger.info("=" * 50)
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\nBot stopped by user")
    except Exception as e:
        logger.error(f"Bot stopped with error: {e}")