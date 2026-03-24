import os
import uuid
import asyncio
import logging
import json
import aiohttp
from pathlib import Path
from typing import Optional, List, Dict
from enum import Enum
from datetime import datetime
from dotenv import load_dotenv
from PIL import Image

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

# ============= Конфигурация =============
class Config:
    # Токен бота
    TOKEN = os.getenv("MAX_BOT_TOKEN", "7557247096:AAFSuv3s-NrHan2v2GKEgjw2kAJBh6rciic")
    
    # Директории
    DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
    WATERMARKS_DIR = Path(os.getenv("WATERMARKS_DIR", "images"))
    TEMP_DIR = Path(os.getenv("TEMP_DIR", "temp"))
    
    # Настройки обработки
    MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "20"))
    MAX_IMAGE_SIZE = int(os.getenv("MAX_IMAGE_SIZE", "1920"))
    
    # Настройки квадрата
    SQUARE = os.getenv("SQUARE", "true").lower() == "true"
    SQUARE_SIZE = int(os.getenv("SQUARE_SIZE", "1280"))
    VERTICAL_SQUARE = os.getenv("VERTICAL_SQUARE", "top")
    HORISONTAL_SQUARE = os.getenv("HORISONTAL_SQUARE", "center")
    
    # Отступы
    MARGIN_LEFT = int(os.getenv("MARGIN_LEFT", "0"))
    MARGIN_RIGHT = int(os.getenv("MARGIN_RIGHT", "0"))
    MARGIN_TOP = int(os.getenv("MARGIN_TOP", "20"))
    MARGIN_BOTTOM = int(os.getenv("MARGIN_BOTTOM", "20"))
    MIN_LEFT = int(os.getenv("MIN_LEFT", "0"))
    MIN_RIGHT = int(os.getenv("MIN_RIGHT", "0"))
    MIN_TOP = int(os.getenv("MIN_TOP", "0"))
    MIN_BOTTOM = int(os.getenv("MIN_BOTTOM", "0"))
    
    # Веб
    HOSTNAME = os.getenv("HOSTNAME", "kvkwm.a124.ru")
    WEB_DIR = os.getenv("WEB_DIR", "")
    
    # Админы
    ADMINS = [int(id.strip()) for id in os.getenv("ADMINS", "393327771").split(",") if id.strip()]
    
    # Настройки бота
    DEFAULT_PARSE_MODE = os.getenv("DEFAULT_PARSE_MODE", "HTML")
    DEFAULT_NOTIFY = os.getenv("DEFAULT_NOTIFY", "true").lower() == "true"
    DEFAULT_DISABLE_LINK_PREVIEW = os.getenv("DEFAULT_DISABLE_LINK_PREVIEW", "false").lower() == "true"
    AUTO_REQUESTS = os.getenv("AUTO_REQUESTS", "true").lower() == "true"

# Создаем необходимые директории
Config.DATA_DIR.mkdir(exist_ok=True)
Config.WATERMARKS_DIR.mkdir(exist_ok=True)
Config.TEMP_DIR.mkdir(exist_ok=True)

# ============= Водяные знаки =============
WATERMARKS = [
    {
        "text": "Край высокой культуры (красный)",
        "path": "kvk_red.png",
        "callback_data": "GPRM",
        "active": True
    },
    {
        "text": "Край высокой культуры (белый)",
        "path": "kvk_white.png",
        "callback_data": "KGBM",
        "active": True
    },
]

# Позиции водяного знака
POSITIONS = [
    {"text": "↖️", "callback_data": "LEFT+UP"},
    {"text": "↙️", "callback_data": "LEFT+DOWN"},
]

# ============= Вспомогательные функции =============
def get_chat_dir(chat_id: int) -> Path:
    """Получает директорию для чата"""
    chat_dir = Config.DATA_DIR / str(chat_id)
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
    # Пробуем разные варианты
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

def change_filename(filename: str, suffix: str = "_wm") -> str:
    """Изменяет имя файла, добавляя суффикс перед расширением"""
    if not filename:
        return "undefined"
    
    parts = filename.rsplit(".", 1)
    if len(parts) == 2:
        return f"{parts[0]}{suffix}.{parts[1]}"
    else:
        return f"{filename}{suffix}"

def process_image(input_path: Path, output_path: Path, watermark_path: Path, position: str) -> bool:
    """Обрабатывает изображение: изменяет размер, обрезает до квадрата, накладывает водяной знак"""
    try:
        with Image.open(input_path).convert("RGBA") as img:
            # Обрезаем до квадрата если нужно
            if Config.SQUARE:
                width, height = img.size
                if width > height:
                    # Горизонтальное фото - обрезаем по центру или верху
                    if Config.HORISONTAL_SQUARE == "top":
                        crop_box = (0, 0, height, height)
                    else:
                        crop_box = ((width - height) // 2, 0, (width + height) // 2, height)
                else:
                    # Вертикальное фото - обрезаем по верху
                    if Config.VERTICAL_SQUARE == "top":
                        crop_box = (0, 0, width, width)
                    else:
                        crop_box = (0, (height - width) // 2, width, (height + width) // 2)
                
                img = img.crop(crop_box)
                img = img.resize((Config.SQUARE_SIZE, Config.SQUARE_SIZE), Image.Resampling.LANCZOS)
            else:
                # Просто уменьшаем если нужно
                if max(img.size) > Config.MAX_IMAGE_SIZE:
                    ratio = Config.MAX_IMAGE_SIZE / max(img.size)
                    new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
                    img = img.resize(new_size, Image.Resampling.LANCZOS)
            
            # Открываем водяной знак
            with Image.open(watermark_path).convert("RGBA") as watermark:
                # Вычисляем отступы
                left = Config.MARGIN_LEFT
                right = Config.MARGIN_RIGHT
                top = Config.MARGIN_TOP
                bottom = Config.MARGIN_BOTTOM
                
                if Config.MARGIN_LEFT > 0:
                    left = (img.size[0] / 100) * Config.MARGIN_LEFT
                if Config.MARGIN_RIGHT > 0:
                    right = (img.size[0] / 100) * Config.MARGIN_RIGHT
                if Config.MARGIN_TOP > 0:
                    top = (img.size[1] / 100) * Config.MARGIN_TOP
                if Config.MARGIN_BOTTOM > 0:
                    bottom = (img.size[1] / 100) * Config.MARGIN_BOTTOM
                
                left = max(left, Config.MIN_LEFT)
                right = max(right, Config.MIN_RIGHT)
                top = max(top, Config.MIN_TOP)
                bottom = max(bottom, Config.MIN_BOTTOM)
                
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
            
            # Сохраняем результат
            img.save(output_path, optimize=True, quality=95)
            return True
            
    except Exception as e:
        logger.error(f"Error processing image: {e}")
        return False

def process_video(input_path: Path, output_path: Path, watermark_path: Path, position: str) -> bool:
    """Обрабатывает видео: накладывает водяной знак"""
    if not MOVIEPY_AVAILABLE:
        return False
    
    try:
        video = VideoFileClip(str(input_path))
        watermark = ImageClip(str(watermark_path)).resize(width=video.w * 0.15).set_duration(video.duration)
        
        if position == "LEFT+UP":
            watermark = watermark.set_position((10, 10))
        elif position == "RIGHT+UP":
            watermark = watermark.set_position((video.w - watermark.w - 10, 10))
        elif position == "LEFT+DOWN":
            watermark = watermark.set_position((10, video.h - watermark.h - 10))
        elif position == "RIGHT+DOWN":
            watermark = watermark.set_position((video.w - watermark.w - 10, video.h - watermark.h - 10))
        else:
            watermark = watermark.set_position(('center', 'center'))
        
        final = CompositeVideoClip([video, watermark])
        final.write_videofile(str(output_path), codec='libx264', audio_codec='aac', verbose=False)
        
        video.close()
        watermark.close()
        final.close()
        
        return True
    except Exception as e:
        logger.error(f"Error processing video: {e}")
        return False

def save_message_data(message_id: str, data: dict):
    """Сохраняет данные сообщения"""
    file_path = Config.DATA_DIR / message_id
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_message_data(message_id: str) -> Optional[dict]:
    """Загружает данные сообщения"""
    file_path = Config.DATA_DIR / message_id
    if file_path.exists():
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None

def delete_message_data(message_id: str):
    """Удаляет данные сообщения"""
    file_path = Config.DATA_DIR / message_id
    if file_path.exists():
        file_path.unlink()

def get_attachments_from_message(message: Message) -> List[dict]:
    """Извлекает вложения из сообщения"""
    attachments = []
    
    # Вложения находятся в message.message.body.attachments
    if hasattr(message, 'message') and message.message:
        if hasattr(message.message, 'body') and message.message.body:
            if hasattr(message.message.body, 'attachments') and message.message.body.attachments:
                for att in message.message.body.attachments:
                    logger.info(f"Found attachment: {att}")
                    
                    # Определяем тип вложения
                    att_type = att.type if hasattr(att, 'type') else None
                    
                    if att_type == 'image':
                        # Получаем URL изображения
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
                    temp_file = Config.TEMP_DIR / f"{uuid.uuid4().hex}"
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
    token=Config.TOKEN,
    parse_mode=ParseMode.HTML,
    notify=Config.DEFAULT_NOTIFY,
    disable_link_preview=Config.DEFAULT_DISABLE_LINK_PREVIEW,
    auto_requests=Config.AUTO_REQUESTS
)
dp = Dispatcher()

# ============= Обработчики =============

# Обработчик команды /start
@dp.message_created(Command("start"))
async def start_command(message: Message, context: Context):
    """Обработчик команды /start"""
    chat_id = get_chat_id(message)
    welcome_text = (
        "👋 Здравствуйте! Я бот для наложения водяных знаков.\n\n"
        "📸 Отправьте мне фото или видео, и я наложу на него выбранный вами водяной знак.\n\n"
        "✨ Доступные водяные знаки:\n"
        "  • Край высокой культуры (красный)\n"
        "  • Край высокой культуры (белый)\n\n"
        "💡 Просто отправьте мне фото или видео!"
    )
    await bot.send_message(chat_id=chat_id, text=welcome_text)

# Обработчик всех сообщений
@dp.message_created()
async def handle_message(message: Message, context: Context):
    """Обработчик всех сообщений"""
    chat_id = get_chat_id(message)
    user_id = get_user_id(message)
    message_id = get_message_id(message)
    
    logger.info(f"Received message from user {user_id} in chat {chat_id}, message_id: {message_id}")
    
    # Получаем вложения из сообщения
    attachments = get_attachments_from_message(message)
    
    if not attachments:
        # Если нет вложений, отправляем подсказку
        await bot.send_message(
            chat_id=chat_id,
            text="📸 Пожалуйста, отправьте мне фото или видео для наложения водяного знака."
        )
        return
    
    # Скачиваем файл
    for att in attachments:
        if 'url' not in att:
            continue
            
        file_path = await download_file_by_url(att['url'])
        if not file_path:
            await bot.send_message(chat_id, "❌ Ошибка при загрузке файла")
            return
        
        # Сохраняем данные сообщения
        file_name = att.get('file_name', f"{uuid.uuid4()}.jpg")
        output_path = file_path.parent / change_filename(file_name)
        
        # Перемещаем файл в папку пользователя
        chat_dir = get_chat_dir(user_id)
        final_path = chat_dir / file_name
        file_path.rename(final_path)
        
        logger.info(f"File saved to: {final_path}")
        
        message_data = {
            "message_id": message_id,
            "chat_id": chat_id,
            "user_id": user_id,
            "file_path": str(final_path),
            "output_path": str(chat_dir / change_filename(file_name)),
            "mime_type": att['mime_type'],
            "file_name": file_name
        }
        save_message_data(message_id, message_data)
        
        # Отправляем клавиатуру выбора водяного знака
        await send_watermark_choice(chat_id, message_id)
        break

async def send_watermark_choice(chat_id: int, message_id: str):
    """Отправляет клавиатуру выбора водяного знака"""
    keyboard = {"inline_keyboard": []}
    
    for wm in WATERMARKS:
        if wm.get("active", True):
            keyboard["inline_keyboard"].append([{
                "text": wm["text"],
                "callback_data": f"{message_id}_{wm['callback_data']}"
            }])
    
    if keyboard["inline_keyboard"]:
        sent_msg = await bot.send_message(
            chat_id=chat_id,
            text="🎨 Какой водяной знак наложить?",
            reply_markup=keyboard
        )
        
        # Сохраняем ID сообщения с клавиатурой
        if sent_msg and hasattr(sent_msg, 'message_id'):
            data = load_message_data(message_id)
            if data:
                data["reply1_id"] = sent_msg.message_id
                save_message_data(message_id, data)

# Обработчик callback запросов
@dp.message_callback()
async def handle_callback(callback: Callback, context: Context):
    """Обработчик callback запросов"""
    if not callback.payload:
        return
    
    logger.info(f"Received callback: {callback.payload}")
    
    # Проверяем, есть ли уже позиция в callback
    if "+" in callback.payload:
        # Это выбор позиции
        parts = callback.payload.split("_")
        if len(parts) >= 3:
            message_id = parts[0]
            position_callback = parts[2] if len(parts) > 2 else parts[1]
            
            # Получаем данные сообщения
            data = load_message_data(message_id)
            if not data:
                await bot.send_callback(
                    callback_id=callback.callback_id,
                    notification="Ошибка: данные не найдены"
                )
                return
            
            # Получаем водяной знак и позицию
            watermark = get_watermark_by_callback(data.get("watermark"))
            position = get_position_by_callback(position_callback)
            
            if not watermark or not position:
                await bot.send_callback(
                    callback_id=callback.callback_id,
                    notification="Ошибка: параметры не найдены"
                )
                return
            
            # Удаляем предыдущие сообщения
            if data.get("reply1_id"):
                try:
                    await bot.delete_message(chat_id=callback.message.chat.id, message_id=data["reply1_id"])
                except:
                    pass
            if data.get("reply2_id"):
                try:
                    await bot.delete_message(chat_id=callback.message.chat.id, message_id=data["reply2_id"])
                except:
                    pass
            
            await bot.send_callback(
                callback_id=callback.callback_id,
                notification=f"Выбран водяной знак {watermark['text']} и расположение {position['text']}. Ожидайте завершения работы."
            )
            
            # Редактируем сообщение
            await bot.edit_message(
                message_id=callback.message.message_id,
                text=f"✅ Выбран водяной знак {watermark['text']} и расположение {position['text']}. Обработка началась..."
            )
            
            # Запускаем обработку
            asyncio.create_task(process_file(data, watermark, position, callback.message.chat.id))
    
    else:
        # Это выбор водяного знака
        parts = callback.payload.split("_")
        if len(parts) >= 2:
            message_id = parts[0]
            watermark_callback = parts[1]
            
            # Получаем данные сообщения
            data = load_message_data(message_id)
            if not data:
                await bot.send_callback(
                    callback_id=callback.callback_id,
                    notification="Ошибка: данные не найдены"
                )
                return
            
            # Сохраняем выбранный водяной знак
            data["watermark"] = watermark_callback
            save_message_data(message_id, data)
            
            # Отправляем клавиатуру выбора позиции
            keyboard = {"inline_keyboard": []}
            for pos in POSITIONS:
                keyboard["inline_keyboard"].append([{
                    "text": pos["text"],
                    "callback_data": f"{message_id}_pos_{pos['callback_data']}"
                }])
            
            sent_msg = await bot.send_message(
                chat_id=callback.message.chat.id,
                text="📍 Где разместить водяной знак?",
                reply_markup=keyboard
            )
            
            # Сохраняем ID сообщения
            if sent_msg and hasattr(sent_msg, 'message_id'):
                data["reply2_id"] = sent_msg.message_id
                save_message_data(message_id, data)
            
            await bot.send_callback(callback_id=callback.callback_id)
            
            # Удаляем сообщение с выбором водяного знака
            await bot.delete_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id
            )

async def process_file(data: dict, watermark: dict, position: dict, chat_id: int):
    """Обрабатывает файл: изменяет размер, накладывает водяной знак, отправляет результат"""
    try:
        file_path = Path(data["file_path"])
        output_path = Path(data["output_path"])
        watermark_path = Config.WATERMARKS_DIR / watermark["path"]
        
        # Проверяем существование водяного знака
        if not watermark_path.exists():
            await bot.send_message(chat_id, f"❌ Ошибка: файл водяного знака {watermark['path']} не найден")
            return
        
        logger.info(f"Processing file: {file_path}")
        logger.info(f"Watermark: {watermark_path}")
        logger.info(f"Position: {position['callback_data']}")
        
        # Отправляем действие "загрузка"
        await bot.send_action(chat_id, SenderAction.UPLOAD_PHOTO)
        
        # Обрабатываем файл
        mime_type = data.get("mime_type", "")
        success = False
        
        if mime_type.startswith("image/"):
            logger.info("Processing image...")
            success = process_image(file_path, output_path, watermark_path, position["callback_data"])
        elif mime_type.startswith("video/"):
            logger.info("Processing video...")
            success = process_video(file_path, output_path, watermark_path, position["callback_data"])
        
        if not success:
            await bot.send_message(chat_id, "❌ Во время выполнения операции произошла ошибка")
            return
        
        logger.info(f"Output file: {output_path}")
        
        # Отправляем результат
        if output_path.exists():
            # Загружаем файл
            upload_data = await bot.get_upload_url(UploadType.INPUT_MEDIA)
            
            with open(output_path, 'rb') as f:
                async with aiohttp.ClientSession() as session:
                    async with session.put(upload_data.url, data=f) as response:
                        if response.status == 200:
                            result = await response.json()
                            
                            input_media = InputMedia(
                                file_id=result.get('fileId', result.get('id')),
                                mime_type='image/png' if mime_type.startswith('image/') else 'video/mp4',
                                file_name=change_filename(data["file_name"])
                            )
                            
                            await bot.send_message(
                                chat_id=chat_id,
                                text="🖼️ Ваш файл с водяным знаком готов!",
                                attachments=[input_media]
                            )
                            logger.info("File sent successfully")
        
        # Удаляем временные файлы
        if file_path.exists():
            file_path.unlink()
        if output_path.exists():
            output_path.unlink()
        
        # Удаляем данные сообщения
        delete_message_data(data["message_id"])
        
    except Exception as e:
        logger.error(f"Error processing file: {e}")
        await bot.send_message(chat_id, f"❌ Ошибка при обработке: {str(e)[:100]}")

async def main():
    """Главная функция"""
    logger.info("=" * 50)
    logger.info("Watermark Bot v1.0 (Python)")
    logger.info(f"Watermarks: {len(WATERMARKS)}")
    for wm in WATERMARKS:
        logger.info(f"  • {wm['text']}")
    
    if MOVIEPY_AVAILABLE:
        logger.info("Video processing: ENABLED")
    else:
        logger.warning("Video processing: DISABLED")
    
    logger.info(f"Max file size: {Config.MAX_FILE_SIZE_MB} MB")
    logger.info("=" * 50)
    
    # Запускаем бота
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\nBot stopped by user")
    except Exception as e:
        logger.error(f"Bot stopped with error: {e}")