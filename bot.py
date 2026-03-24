import os
import uuid
import asyncio
import logging
import json
import aiohttp
from pathlib import Path
from typing import Optional, List, Dict
from datetime import datetime
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

# Импортируем настройки из params.py
from params import config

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
from maxapi.types.callback import Callback
from maxapi.enums.sender_action import SenderAction
from maxapi.enums.upload_type import UploadType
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

# ============= Создание тестовых водяных знаков =============
def create_test_watermarks():
    """Создает тестовые PNG водяные знаки если их нет"""
    size = (400, 100)
    
    # Проверяем и создаем красный водяной знак
    red_path = BotConfig.WATERMARKS_DIR / "kvk_red.png"
    if not red_path.exists():
        img_red = Image.new('RGBA', size, (255, 0, 0, 180))
        draw = ImageDraw.Draw(img_red)
        try:
            font = ImageFont.truetype("arial.ttf", 36)
        except:
            font = ImageFont.load_default()
        draw.text((50, 30), "WATERMARK", fill=(255, 255, 255, 255), font=font)
        img_red.save(red_path)
        logger.info(f"Created test watermark: {red_path}")
    
    # Проверяем и создаем белый водяной знак
    white_path = BotConfig.WATERMARKS_DIR / "kvk_white.png"
    if not white_path.exists():
        img_white = Image.new('RGBA', size, (255, 255, 255, 180))
        draw = ImageDraw.Draw(img_white)
        draw.text((50, 30), "WATERMARK", fill=(0, 0, 0, 255), font=font)
        img_white.save(white_path)
        logger.info(f"Created test watermark: {white_path}")

# Создаем водяные знаки при запуске
create_test_watermarks()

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
    """Обрабатывает изображение: изменяет размер, обрезает до квадрата, накладывает водяной знак"""
    try:
        with Image.open(input_path).convert("RGBA") as img:
            # Обрезаем до квадрата если нужно
            if BotConfig.SQUARE and crop_for_avatar:
                width, height = img.size
                if width > height:
                    # Горизонтальное фото - обрезаем по центру или верху
                    if BotConfig.HORISONTAL_SQUARE == "top":
                        crop_box = (0, 0, height, height)
                    else:
                        crop_box = ((width - height) // 2, 0, (width + height) // 2, height)
                else:
                    # Вертикальное фото - обрезаем по верху
                    if BotConfig.VERTICAL_SQUARE == "top":
                        crop_box = (0, 0, width, width)
                    else:
                        crop_box = (0, (height - width) // 2, width, (height + width) // 2)
                
                img = img.crop(crop_box)
                img = img.resize((BotConfig.SQUARE_SIZE, BotConfig.SQUARE_SIZE), Image.Resampling.LANCZOS)
            else:
                # Если не нужно кадрировать для аватара, просто масштабируем до максимального размера
                if max(img.size) > BotConfig.MAX_IMAGE_SIZE:
                    ratio = BotConfig.MAX_IMAGE_SIZE / max(img.size)
                    new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
                    img = img.resize(new_size, Image.Resampling.LANCZOS)
            
            # Открываем водяной знак
            with Image.open(watermark_path).convert("RGBA") as watermark:
                # Изменяем размер водяного знака (15% от ширины изображения)
                wm_width = int(img.size[0] * 0.15)
                wm_height = int(watermark.size[1] * (wm_width / watermark.size[0]))
                watermark = watermark.resize((wm_width, wm_height), Image.Resampling.LANCZOS)
                
                # Вычисляем отступы
                left = BotConfig.MARGIN_LEFT
                right = BotConfig.MARGIN_RIGHT
                top = BotConfig.MARGIN_TOP
                bottom = BotConfig.MARGIN_BOTTOM
                
                if BotConfig.MARGIN_LEFT > 0:
                    left = (img.size[0] / 100) * BotConfig.MARGIN_LEFT
                if BotConfig.MARGIN_RIGHT > 0:
                    right = (img.size[0] / 100) * BotConfig.MARGIN_RIGHT
                if BotConfig.MARGIN_TOP > 0:
                    top = (img.size[1] / 100) * BotConfig.MARGIN_TOP
                if BotConfig.MARGIN_BOTTOM > 0:
                    bottom = (img.size[1] / 100) * BotConfig.MARGIN_BOTTOM
                
                left = max(left, BotConfig.MIN_LEFT)
                right = max(right, BotConfig.MIN_RIGHT)
                top = max(top, BotConfig.MIN_TOP)
                bottom = max(bottom, BotConfig.MIN_BOTTOM)
                
                # Позиционирование
                if position == "LEFT+UP":
                    x, y = left, top
                elif position == "RIGHT+UP":
                    x, y = img.size[0] - watermark.size[0] - right, top
                elif position == "LEFT+DOWN":
                    x, y = left, img.size[1] - watermark.size[1] - bottom
                elif position == "RIGHT+DOWN":
                    x, y = img.size[0] - watermark.size[0] - right, img.size[1] - watermark.size[1] - bottom
                else:  # CENTER
                    x, y = (img.size[0] - watermark.size[0]) // 2, (img.size[1] - watermark.size[1]) // 2
                
                # Накладываем водяной знак
                img.paste(watermark, (int(x), int(y)), watermark)
            
            # Сохраняем результат в PNG
            output_path = output_path.with_suffix('.png')
            img.save(output_path, format='PNG', optimize=True)
            logger.info(f"Image saved to {output_path}")
            return True
            
    except Exception as e:
        logger.error(f"Error processing image: {e}")
        return False

def process_video(input_path: Path, output_path: Path, watermark_path: Path, position: str) -> bool:
    """Обрабатывает видео: накладывает водяной знак"""
    if not MOVIEPY_AVAILABLE:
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
            except:
                # Если не работает, используем Transform
                from moviepy.video.fx import resize
                watermark = watermark.fx(resize, width=video.w * 0.15)
        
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
        
        # Сохраняем результат - убираем параметр verbose
        output_path = output_path.with_suffix('.mp4')
        
        # Пробуем разные варианты write_videofile
        try:
            # Вариант без verbose
            final.write_videofile(str(output_path), codec='libx264', audio_codec='aac')
        except TypeError:
            try:
                # Вариант с logger=None
                final.write_videofile(str(output_path), codec='libx264', audio_codec='aac', logger=None)
            except TypeError:
                try:
                    # Вариант только с основными параметрами
                    final.write_videofile(str(output_path))
                except Exception as e:
                    logger.error(f"Error writing video: {e}")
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

def get_attachments_from_message(message: Message) -> List[dict]:
    """Извлекает вложения из сообщения"""
    attachments = []
    
    if hasattr(message, 'message') and message.message:
        if hasattr(message.message, 'body') and message.message.body:
            if hasattr(message.message.body, 'attachments') and message.message.body.attachments:
                for att in message.message.body.attachments:
                    logger.info(f"Found attachment: {att}")
                    att_type = att.type if hasattr(att, 'type') else None
                    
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

# ============= Инициализация бота =============
bot = Bot(
    token=BotConfig.TOKEN,
    parse_mode=ParseMode.HTML,
    notify=BotConfig.DEFAULT_NOTIFY,
    disable_link_preview=BotConfig.DEFAULT_DISABLE_LINK_PREVIEW,
    auto_requests=BotConfig.AUTO_REQUESTS
)
dp = Dispatcher()

# ============= Единый обработчик всех сообщений =============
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
    
    attachments = get_attachments_from_message(message)
    
    if attachments:
        logger.info(f"Found {len(attachments)} attachment(s)")
        await handle_media_message(chat_id, user_id, attachments)
        return
    
    if text and text.strip():
        logger.info(f"Processing as text message: '{text}'")
        await handle_text_message(chat_id, user_id, text.strip())
        return
    
    logger.info("No content to process")

async def handle_media_message(chat_id: int, user_id: int, attachments: List[dict]):
    """Обрабатывает медиа-сообщения"""
    logger.info(f"Handling media message from user {user_id}")
    
    for att in attachments:
        if 'url' not in att:
            continue
            
        file_path = await download_file_by_url(att['url'])
        if not file_path:
            await bot.send_message(chat_id, "❌ Ошибка при загрузке файла")
            return
        
        file_name = att.get('file_name', f"{uuid.uuid4()}.jpg")
        output_path = file_path.parent / change_filename(file_name)
        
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
            "step": "waiting_watermark"
        }
        save_message_data(session_id, message_data)
        
        await send_watermark_choice(chat_id, session_id)
        break

async def send_watermark_choice(chat_id: int, session_id: str):
    """Отправляет простой текст с вариантами водяных знаков"""
    text = "🎨 Какой водяной знак наложить?\n\n"
    for i, wm in enumerate(WATERMARKS, 1):
        if wm.get("active", True):
            text += f"{i}. {wm['text']}\n"
    
    text += "\nНапишите номер выбранного варианта:"
    
    logger.info(f"Sending watermark choice to chat {chat_id}")
    await bot.send_message(chat_id=chat_id, text=text)

async def send_position_choice(chat_id: int, session_id: str):
    """Отправляет простой текст с вариантами позиций"""
    text = "📍 Где разместить водяной знак?\n\n"
    for i, pos in enumerate(POSITIONS, 1):
        text += f"{i}. {pos['text']}\n"
    
    text += "\nНапишите номер выбранного варианта:"
    
    logger.info(f"Sending position choice to chat {chat_id}")
    await bot.send_message(chat_id=chat_id, text=text)

async def send_crop_choice(chat_id: int, session_id: str):
    """Отправляет вопрос о кадрировании для аватара"""
    text = "👤 Требуется ли оптимизировать результат для аватарки?\n\n"
    text += "Кадрирование сделает фото квадратным, что идеально подходит для аватаров в социальных сетях.\n\n"
    
    for i, opt in enumerate(CROP_OPTIONS, 1):
        text += f"{i}. {opt['text']}\n"
    
    text += "\nНапишите номер выбранного варианта:"
    
    logger.info(f"Sending crop choice to chat {chat_id}")
    await bot.send_message(chat_id=chat_id, text=text)

async def handle_text_message(chat_id: int, user_id: int, text: str):
    """Обрабатывает текстовые ответы"""
    logger.info(f"Handling text message: '{text}' from user {user_id}")
    
    session_files = list(BotConfig.DATA_DIR.glob("*"))
    logger.info(f"Searching in {len(session_files)} session files")
    
    active_session = None
    
    for session_file in session_files:
        if session_file.is_file():
            try:
                data = load_message_data(session_file.name)
                if data and data.get("user_id") == user_id:
                    step = data.get("step")
                    if step in ["waiting_watermark", "waiting_position", "waiting_crop"]:
                        active_session = data
                        logger.info(f"Found active session: {session_file.name} with step={step}")
                        break
            except Exception as e:
                logger.error(f"Error loading {session_file.name}: {e}")
    
    if not active_session:
        logger.info(f"No active session found for user {user_id}")
        return
    
    try:
        choice = int(text)
        logger.info(f"Parsed choice: {choice}")
        
        if active_session["step"] == "waiting_watermark":
            if 1 <= choice <= len(WATERMARKS):
                watermark = WATERMARKS[choice - 1]
                active_session["watermark"] = watermark["callback_data"]
                active_session["step"] = "waiting_position"
                save_message_data(active_session["session_id"], active_session)
                
                logger.info(f"Watermark selected: {watermark['text']}")
                await send_position_choice(chat_id, active_session["session_id"])
            else:
                logger.warning(f"Invalid watermark choice: {choice}")
                await bot.send_message(chat_id, "❌ Неверный номер. Пожалуйста, выберите номер из списка (1 или 2).")
                
        elif active_session["step"] == "waiting_position":
            if 1 <= choice <= len(POSITIONS):
                position = POSITIONS[choice - 1]
                active_session["position"] = position["callback_data"]
                active_session["step"] = "waiting_crop"
                save_message_data(active_session["session_id"], active_session)
                
                logger.info(f"Position selected: {position['text']}")
                await send_crop_choice(chat_id, active_session["session_id"])
            else:
                logger.warning(f"Invalid position choice: {choice}")
                await bot.send_message(chat_id, "❌ Неверный номер. Пожалуйста, выберите номер из списка (1 или 2).")
        
        elif active_session["step"] == "waiting_crop":
            if 1 <= choice <= len(CROP_OPTIONS):
                crop_option = CROP_OPTIONS[choice - 1]
                active_session["crop_for_avatar"] = crop_option["crop"]
                active_session["step"] = "processing"
                save_message_data(active_session["session_id"], active_session)
                
                watermark = get_watermark_by_callback(active_session["watermark"])
                position = get_position_by_callback(active_session["position"])
                
                logger.info(f"Crop option selected: {crop_option['text']}")
                
                crop_text = "кадрированием для аватара" if crop_option["crop"] else "без кадрирования"
                await bot.send_message(
                    chat_id=chat_id,
                    text=f"✅ Выбран водяной знак {watermark['text']}, расположение {position['text']} и {crop_text}. Обработка началась..."
                )
                
                asyncio.create_task(process_file(active_session, watermark, position, crop_option["crop"], chat_id))
            else:
                logger.warning(f"Invalid crop choice: {choice}")
                await bot.send_message(chat_id, "❌ Неверный номер. Пожалуйста, выберите номер из списка (1 или 2).")
                
    except ValueError:
        logger.warning(f"Invalid number format: {text}")
        await bot.send_message(chat_id, "❌ Пожалуйста, введите номер варианта.")

# async def process_file(data: dict, watermark: dict, position: dict, crop_for_avatar: bool, chat_id: int):
#     """Обрабатывает файл: изменяет размер, накладывает водяной знак, отправляет результат"""
#     try:
#         file_path = Path(data["file_path"])
#         output_path = Path(data["output_path"])
#         watermark_path = BotConfig.WATERMARKS_DIR / watermark["path"]
        
#         logger.info(f"Watermark path: {watermark_path}")
#         logger.info(f"Watermark exists: {watermark_path.exists()}")
#         logger.info(f"Crop for avatar: {crop_for_avatar}")
        
#         if not watermark_path.exists():
#             error_msg = f"❌ Ошибка: файл водяного знака {watermark['path']} не найден"
#             logger.error(error_msg)
#             await bot.send_message(chat_id, error_msg)
#             return
        
#         logger.info(f"Processing file: {file_path}")
#         logger.info(f"Watermark: {watermark_path}")
#         logger.info(f"Position: {position['callback_data']}")
        
#         await bot.send_action(chat_id, SenderAction.TYPING_ON)
        
#         mime_type = data.get("mime_type", "")
#         success = False
        
#         if mime_type.startswith("image/"):
#             logger.info("Processing image...")
#             success = process_image(file_path, output_path, watermark_path, position["callback_data"], crop_for_avatar)
#         elif mime_type.startswith("video/"):
#             logger.info("Processing video...")
#             # Для видео пока не поддерживаем кадрирование, просто предупреждаем
#             if not crop_for_avatar:
#                 logger.info("Video cropping not supported, processing without cropping")
#             success = process_video(file_path, output_path, watermark_path, position["callback_data"])
        
#         if not success:
#             await bot.send_message(chat_id, "❌ Во время выполнения операции произошла ошибка")
#             return
        
#         final_output = output_path.with_suffix('.png' if mime_type.startswith('image/') else '.mp4')
#         logger.info(f"Output file exists: {final_output.exists()}")
        
#         if final_output.exists():
#             # Отправляем файл напрямую, создавая InputMedia из локального файла
#             try:
#                 # Создаем InputMedia с путем к файлу
#                 input_media = InputMedia(str(final_output))
                
#                 # Устанавливаем mime_type если нужно
#                 if hasattr(input_media, 'mime_type'):
#                     input_media.mime_type = 'image/png' if mime_type.startswith('image/') else 'video/mp4'
                
#                 # Отправляем сообщение с файлом
#                 crop_text = " с кадрированием для аватарки" if crop_for_avatar else ""
#                 await bot.send_message(
#                     chat_id=chat_id,
#                     text=f"🖼️ Ваш файл{crop_text} с водяным знаком готов!",
#                     attachments=[input_media]
#                 )
#                 logger.info("File sent successfully")
                
#             except Exception as e:
#                 logger.error(f"Error sending file directly: {e}")
                
#                 # Если не получилось отправить напрямую, пробуем загрузить через API
#                 logger.info("Trying upload via API...")
#                 upload_data = await bot.get_upload_url(UploadType.FILE)
#                 logger.info(f"Upload URL: {upload_data.url}")
                
#                 with open(final_output, 'rb') as f:
#                     file_content = f.read()
                
#                 async with aiohttp.ClientSession() as session:
#                     form_data = aiohttp.FormData()
#                     form_data.add_field('data', file_content, filename=final_output.name)
                    
#                     async with session.post(upload_data.url, data=form_data) as response:
#                         if response.status == 200:
#                             result = await response.json()
#                             logger.info(f"Upload result: {result}")
                            
#                             file_id = result.get('fileId') or result.get('id')
                            
#                             if file_id:
#                                 # Создаем InputMedia с file_id
#                                 input_media = InputMedia(file_id)
#                                 if hasattr(input_media, 'mime_type'):
#                                     input_media.mime_type = 'image/png' if mime_type.startswith('image/') else 'video/mp4'
                                
#                                 crop_text = " с кадрированием для аватарки" if crop_for_avatar else ""
#                                 await bot.send_message(
#                                     chat_id=chat_id,
#                                     text=f"🖼️ Ваш файл{crop_text} с водяным знаком готов!",
#                                     attachments=[input_media]
#                                 )
#                                 logger.info("File sent successfully via upload")
#                             else:
#                                 logger.error(f"No file_id in response: {result}")
#                                 await bot.send_message(chat_id, "❌ Ошибка: не удалось получить ID файла")
#                         else:
#                             response_text = await response.text()
#                             logger.error(f"Failed to upload file: {response.status}, {response_text}")
#                             await bot.send_message(chat_id, f"❌ Ошибка загрузки файла: {response.status}")
        
#         # Удаляем временные файлы
#         if file_path.exists():
#             file_path.unlink()
#         if final_output.exists():
#             final_output.unlink()
        
#         delete_message_data(data["session_id"])
        
#     except Exception as e:
#         logger.error(f"Error processing file: {e}", exc_info=True)
#         try:
#             await bot.send_message(chat_id, f"❌ Ошибка при обработке: {str(e)[:100]}")
#         except Exception as send_error:
#             logger.error(f"Error sending error message: {send_error}")
            

async def process_file(data: dict, watermark: dict, position: dict, crop_for_avatar: bool, chat_id: int):
    """Обрабатывает файл: изменяет размер, накладывает водяной знак, отправляет результат"""
    try:
        file_path = Path(data["file_path"])
        output_path = Path(data["output_path"])
        watermark_path = BotConfig.WATERMARKS_DIR / watermark["path"]
        
        logger.info(f"Watermark path: {watermark_path}")
        logger.info(f"Watermark exists: {watermark_path.exists()}")
        logger.info(f"Crop for avatar: {crop_for_avatar}")
        
        if not watermark_path.exists():
            error_msg = "Ошибка: файл водяного знака {} не найден".format(watermark['path'])
            logger.error(error_msg)
            await bot.send_message(chat_id, error_msg)
            return
        
        logger.info(f"Processing file: {file_path}")
        logger.info(f"Watermark: {watermark_path}")
        logger.info(f"Position: {position['callback_data']}")
        
        await bot.send_action(chat_id, SenderAction.TYPING_ON)
        
        mime_type = data.get("mime_type", "")
        success = False
        
        if mime_type.startswith("image/"):
            logger.info("Processing image...")
            success = process_image(file_path, output_path, watermark_path, position["callback_data"], crop_for_avatar)
        elif mime_type.startswith("video/"):
            logger.info("Processing video...")
            # Для видео пока не поддерживаем кадрирование, просто предупреждаем
            if not crop_for_avatar:
                logger.info("Video cropping not supported, processing without cropping")
            success = process_video(file_path, output_path, watermark_path, position["callback_data"])
        
        if not success:
            error_msg = "Во время выполнения операции произошла ошибка"
            logger.error(error_msg)
            await bot.send_message(chat_id, error_msg)
            return
        
        final_output = output_path.with_suffix('.png' if mime_type.startswith('image/') else '.mp4')
        logger.info(f"Output file exists: {final_output.exists()}")
        
        if final_output.exists():
            # Отправляем файл напрямую, создавая InputMedia из локального файла
            try:
                # Создаем InputMedia с путем к файлу
                input_media = InputMedia(str(final_output))
                
                # Устанавливаем mime_type если нужно
                if hasattr(input_media, 'mime_type'):
                    input_media.mime_type = 'image/png' if mime_type.startswith('image/') else 'video/mp4'
                
                # Отправляем сообщение с файлом
                crop_text = " с кадрированием для аватарки" if crop_for_avatar else ""
                await bot.send_message(
                    chat_id=chat_id,
                    text=f"Ваш файл{crop_text} с водяным знаком готов!",
                    attachments=[input_media]
                )
                logger.info("File sent successfully")
                
            except Exception as e:
                logger.error(f"Error sending file directly: {e}")
                
                # Если не получилось отправить напрямую, пробуем загрузить через API
                logger.info("Trying upload via API...")
                try:
                    upload_data = await bot.get_upload_url(UploadType.FILE)
                    logger.info(f"Upload URL: {upload_data.url}")
                    
                    with open(final_output, 'rb') as f:
                        file_content = f.read()
                    
                    async with aiohttp.ClientSession() as session:
                        form_data = aiohttp.FormData()
                        form_data.add_field('data', file_content, filename=final_output.name)
                        
                        async with session.post(upload_data.url, data=form_data) as response:
                            if response.status == 200:
                                result = await response.json()
                                logger.info(f"Upload result: {result}")
                                
                                file_id = result.get('fileId') or result.get('id')
                                
                                if file_id:
                                    # Создаем InputMedia с file_id
                                    input_media = InputMedia(file_id)
                                    if hasattr(input_media, 'mime_type'):
                                        input_media.mime_type = 'image/png' if mime_type.startswith('image/') else 'video/mp4'
                                    
                                    crop_text = " с кадрированием для аватарки" if crop_for_avatar else ""
                                    await bot.send_message(
                                        chat_id=chat_id,
                                        text=f"Ваш файл{crop_text} с водяным знаком готов!",
                                        attachments=[input_media]
                                    )
                                    logger.info("File sent successfully via upload")
                                else:
                                    logger.error(f"No file_id in response: {result}")
                                    await bot.send_message(chat_id, "Ошибка: не удалось получить ID файла")
                            else:
                                response_text = await response.text()
                                logger.error(f"Failed to upload file: {response.status}, {response_text}")
                                await bot.send_message(chat_id, f"Ошибка загрузки файла: {response.status}")
                except Exception as upload_error:
                    logger.error(f"Upload error: {upload_error}")
                    await bot.send_message(chat_id, "Ошибка при загрузке файла")
        
        # Удаляем временные файлы
        try:
            if file_path.exists():
                file_path.unlink()
            if final_output.exists():
                final_output.unlink()
        except Exception as e:
            logger.error(f"Error deleting temp files: {e}")
        
        delete_message_data(data["session_id"])
        
    except Exception as e:
        logger.error(f"Error processing file: {e}", exc_info=True)
        try:
            await bot.send_message(chat_id, "Ошибка при обработке файла")
        except Exception as send_error:
            logger.error(f"Error sending error message: {send_error}")

            
# Обработчик команды /start
@dp.message_created(Command("start"))
async def start_command(message: Message, context: Context):
    """Обработчик команды /start"""
    chat_id = get_chat_id(message)
    welcome_text = (
        "👋 Здравствуйте! Я бот для наложения водяных знаков.\n\n"
        "📸 Отправьте мне фото или видео, и я наложу на него выбранный вами водяной знак.\n\n"
        "✨ Доступные водяные знаки:\n"
    )
    
    for wm in WATERMARKS:
        if wm.get("active", True):
            welcome_text += f"  • {wm['text']}\n"
    
    welcome_text += "\n💡 Просто отправьте мне фото или видео!"
    
    await bot.send_message(chat_id=chat_id, text=welcome_text)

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