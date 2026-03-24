import os
import uuid
import asyncio
import logging
from pathlib import Path
from typing import Optional, List, Dict
from enum import Enum
from dotenv import load_dotenv
from PIL import Image

# Загружаем переменные окружения
load_dotenv()

# Проверяем наличие moviepy
try:
    from moviepy import VideoFileClip, CompositeVideoClip, ImageClip
    MOVIEPY_AVAILABLE = os.getenv("ENABLE_VIDEO_PROCESSING", "true").lower() == "true"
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
from maxapi.filters.command import Command

# Настройка логирования
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE = os.getenv("LOG_FILE", "bot.log")

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Конфигурация из .env
class Config:
    # Токен бота
    TOKEN = os.getenv("MAX_BOT_TOKEN")
    if not TOKEN:
        raise ValueError("MAX_BOT_TOKEN not found in .env file")
    
    # Директории
    WATERMARKS_DIR = Path(os.getenv("WATERMARKS_DIR", "watermarks"))
    TEMP_DIR = Path(os.getenv("TEMP_DIR", "temp"))
    UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
    
    # Настройки обработки
    MAX_IMAGE_SIZE = int(os.getenv("MAX_IMAGE_SIZE", "1920"))
    WATERMARK_SIZE_PERCENT = int(os.getenv("WATERMARK_SIZE_PERCENT", "15"))
    WATERMARK_OPACITY = int(os.getenv("WATERMARK_OPACITY", "255"))
    IMAGE_QUALITY = int(os.getenv("IMAGE_QUALITY", "95"))
    
    # Лимиты
    MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "50"))
    MAX_FILES_PER_REQUEST = int(os.getenv("MAX_FILES_PER_REQUEST", "10"))
    
    # Производительность
    MAX_CONCURRENT_TASKS = int(os.getenv("MAX_CONCURRENT_TASKS", "5"))
    TASK_TIMEOUT_SECONDS = int(os.getenv("TASK_TIMEOUT_SECONDS", "300"))
    
    # Безопасность
    ADMIN_IDS = [int(id.strip()) for id in os.getenv("ADMIN_IDS", "").split(",") if id.strip()]
    WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
    
    # Webhook
    WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")
    
    # Настройки бота
    DEFAULT_PARSE_MODE = os.getenv("DEFAULT_PARSE_MODE", "HTML")
    DEFAULT_NOTIFY = os.getenv("DEFAULT_NOTIFY", "true").lower() == "true"
    DEFAULT_DISABLE_LINK_PREVIEW = os.getenv("DEFAULT_DISABLE_LINK_PREVIEW", "false").lower() == "true"
    AUTO_REQUESTS = os.getenv("AUTO_REQUESTS", "true").lower() == "true"

# Создаем необходимые директории
Config.WATERMARKS_DIR.mkdir(exist_ok=True)
Config.TEMP_DIR.mkdir(exist_ok=True)
Config.UPLOAD_DIR.mkdir(exist_ok=True)

# Загружаем водяные знаки
WATERMARKS = {}
for file_path in Config.WATERMARKS_DIR.glob("*.png"):
    name = file_path.stem
    WATERMARKS[name] = file_path

if not WATERMARKS:
    logger.warning("No watermarks found in watermarks directory")

# Позиции водяного знака
class WatermarkPositions(Enum):
    TOP_LEFT = "↖️ Верхний левый"
    TOP_RIGHT = "↗️ Верхний правый"
    BOTTOM_LEFT = "↙️ Нижний левый"
    BOTTOM_RIGHT = "↘️ Нижний правый"
    CENTER = "🎯 Центр"

# Класс для хранения информации о группе файлов
class MediaGroup:
    def __init__(self, user_id: int, files: List[dict]):
        self.id = uuid.uuid4().hex
        self.user_id = user_id
        self.files = files
        self.watermark = None
        self.position = None
        self.created_at = asyncio.get_event_loop().time()

def add_watermark_to_image(image_path: Path, watermark_path: Path, position: WatermarkPositions) -> Optional[Path]:
    """Накладывает водяной знак на изображение"""
    try:
        with Image.open(image_path).convert("RGBA") as img:
            # Уменьшаем изображение если нужно
            if max(img.size) > Config.MAX_IMAGE_SIZE:
                ratio = Config.MAX_IMAGE_SIZE / max(img.size)
                new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
                img = img.resize(new_size, Image.Resampling.LANCZOS)
            
            with Image.open(watermark_path).convert("RGBA") as watermark:
                # Размер водяного знака
                watermark_width = int(img.size[0] * (Config.WATERMARK_SIZE_PERCENT / 100))
                watermark_height = int(watermark.size[1] * (watermark_width / watermark.size[0]))
                watermark = watermark.resize((watermark_width, watermark_height), Image.Resampling.LANCZOS)
                
                # Регулируем прозрачность
                if Config.WATERMARK_OPACITY < 255:
                    alpha = watermark.split()[3]
                    alpha = alpha.point(lambda p: p * Config.WATERMARK_OPACITY // 255)
                    watermark.putalpha(alpha)
                
                # Позиционирование
                if position == WatermarkPositions.TOP_LEFT:
                    x, y = 10, 10
                elif position == WatermarkPositions.TOP_RIGHT:
                    x, y = img.size[0] - watermark_width - 10, 10
                elif position == WatermarkPositions.BOTTOM_LEFT:
                    x, y = 10, img.size[1] - watermark_height - 10
                elif position == WatermarkPositions.BOTTOM_RIGHT:
                    x, y = img.size[0] - watermark_width - 10, img.size[1] - watermark_height - 10
                else:  # CENTER
                    x, y = (img.size[0] - watermark_width) // 2, (img.size[1] - watermark_height) // 2
                
                # Накладываем водяной знак
                img.paste(watermark, (x, y), watermark)
            
            # Сохраняем результат
            output_path = Config.TEMP_DIR / f"watermarked_{image_path.name}"
            img.save(output_path, optimize=True, quality=Config.IMAGE_QUALITY)
            return output_path
    except Exception as e:
        logger.error(f"Error processing image: {e}")
        return None

def add_watermark_to_video(video_path: Path, watermark_path: Path, position: WatermarkPositions) -> Optional[Path]:
    """Накладывает водяной знак на видео"""
    if not MOVIEPY_AVAILABLE:
        return None
    
    try:
        video = VideoFileClip(str(video_path))
        watermark = ImageClip(str(watermark_path)).resize(width=video.w * 0.15).set_duration(video.duration)
        
        if position == WatermarkPositions.TOP_LEFT:
            watermark = watermark.set_position((10, 10))
        elif position == WatermarkPositions.TOP_RIGHT:
            watermark = watermark.set_position((video.w - watermark.w - 10, 10))
        elif position == WatermarkPositions.BOTTOM_LEFT:
            watermark = watermark.set_position((10, video.h - watermark.h - 10))
        elif position == WatermarkPositions.BOTTOM_RIGHT:
            watermark = watermark.set_position((video.w - watermark.w - 10, video.h - watermark.h - 10))
        else:
            watermark = watermark.set_position(('center', 'center'))
        
        final = CompositeVideoClip([video, watermark])
        output_path = Config.TEMP_DIR / f"watermarked_{video_path.stem}.mp4"
        final.write_videofile(str(output_path), codec='libx264', audio_codec='aac', verbose=False)
        
        video.close()
        watermark.close()
        final.close()
        
        return output_path
    except Exception as e:
        logger.error(f"Error processing video: {e}")
        return None

async def download_file(bot: Bot, file_id: str, file_name: str = "file") -> Optional[Path]:
    """Скачивает файл из Max"""
    try:
        upload_data = await bot.get_upload_url(UploadType.INPUT_MEDIA)
        temp_file = Config.TEMP_DIR / f"{file_id}_{uuid.uuid4().hex}"
        
        async with bot._session.get(upload_data.url) as response:
            if response.status != 200:
                raise Exception(f"Failed to download: {response.status}")
            
            content = await response.read()
            
            # Проверяем размер файла
            if len(content) > Config.MAX_FILE_SIZE_MB * 1024 * 1024:
                raise Exception(f"File too large: {len(content)} bytes")
            
            with open(temp_file, 'wb') as f:
                f.write(content)
        
        return temp_file
    except Exception as e:
        logger.error(f"Download error: {e}")
        return None

def get_attachments_from_message(message: Message) -> List[dict]:
    """Извлекает вложения из сообщения"""
    attachments = []
    
    # Проверяем наличие вложений в разных полях
    if hasattr(message, 'image') and message.image:
        attachments.append({
            'attachment': message.image,
            'type': 'image',
            'mime_type': getattr(message.image, 'mime_type', 'image/jpeg'),
            'file_id': getattr(message.image, 'file_id', None)
        })
    
    if hasattr(message, 'video') and message.video:
        attachments.append({
            'attachment': message.video,
            'type': 'video',
            'mime_type': getattr(message.video, 'mime_type', 'video/mp4'),
            'file_id': getattr(message.video, 'file_id', None)
        })
    
    if hasattr(message, 'document') and message.document:
        # Проверяем тип документа
        mime_type = getattr(message.document, 'mime_type', '')
        if mime_type.startswith('image/'):
            file_type = 'image'
        elif mime_type.startswith('video/'):
            file_type = 'video'
        else:
            file_type = 'document'
        
        attachments.append({
            'attachment': message.document,
            'type': file_type,
            'mime_type': mime_type,
            'file_id': getattr(message.document, 'file_id', None)
        })
    
    # Проверяем attachments (если есть)
    if hasattr(message, 'attachments') and message.attachments:
        for att in message.attachments:
            mime_type = getattr(att, 'mime_type', '')
            if mime_type.startswith('image/'):
                file_type = 'image'
            elif mime_type.startswith('video/'):
                file_type = 'video'
            else:
                file_type = 'unknown'
            
            attachments.append({
                'attachment': att,
                'type': file_type,
                'mime_type': mime_type,
                'file_id': getattr(att, 'file_id', None)
            })
    
    return attachments

def get_user_id(message: Message) -> int:
    """Получает ID пользователя из сообщения"""
    if hasattr(message, 'from_user') and message.from_user:
        # Пробуем разные атрибуты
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

# Инициализация бота и диспетчера
bot = Bot(
    token=Config.TOKEN,
    parse_mode=Config.DEFAULT_PARSE_MODE,
    notify=Config.DEFAULT_NOTIFY,
    disable_link_preview=Config.DEFAULT_DISABLE_LINK_PREVIEW,
    auto_requests=Config.AUTO_REQUESTS
)
dp = Dispatcher()

# Хранилище групп
groups: Dict[str, MediaGroup] = {}

# ============= Обработчики событий =============

# Обработчик команды /start
@dp.message_created(Command("start"))
async def start_command(message: Message, context: Context):
    """Обработчик команды /start"""
    user_id = get_user_id(message)
    is_admin = user_id in Config.ADMIN_IDS
    
    welcome_text = (
        "👋 Привет! Я бот для наложения водяных знаков.\n\n"
        "📸 Отправьте мне фото или видео, и я добавлю на них водяной знак.\n\n"
        "📋 Доступные водяные знаки:\n"
    )
    
    # Добавляем список доступных водяных знаков
    for name in WATERMARKS.keys():
        welcome_text += f"  • {name.replace('_', ' ').title()}\n"
    
    welcome_text += "\n🌐 Также доступен веб-интерфейс для загрузки файлов."
    
    if is_admin:
        welcome_text += "\n\n🔧 Вы администратор. Используйте /stats для статистики."
    
    await message.reply(welcome_text)

# Обработчик команды /stats
@dp.message_created(Command("stats"))
async def stats_command(message: Message, context: Context):
    """Статистика бота (только для админов)"""
    user_id = get_user_id(message)
    
    if user_id not in Config.ADMIN_IDS:
        await message.reply("⛔ У вас нет прав для этой команды")
        return
    
    stats = f"""
📊 Статистика бота:
• Активных задач: {len(groups)}
• Всего обработано: {len(groups)} групп
• Водяных знаков: {len(WATERMARKS)}
• Поддержка видео: {'✅' if MOVIEPY_AVAILABLE else '❌'}
• Макс. размер файла: {Config.MAX_FILE_SIZE_MB} MB
    """
    
    await message.reply(stats)

# Обработчик для всех сообщений с вложениями
@dp.message_created()
async def handle_media(message: Message, context: Context):
    """Обработчик медиа-файлов"""
    # Получаем вложения из сообщения
    attachments = get_attachments_from_message(message)
    
    # Проверяем количество файлов
    if len(attachments) > Config.MAX_FILES_PER_REQUEST:
        await message.reply(f"❌ Слишком много файлов. Максимум: {Config.MAX_FILES_PER_REQUEST}")
        return
    
    # Проверяем наличие вложений
    if not attachments:
        # Если нет вложений, игнорируем (это текстовое сообщение)
        return
    
    # Фильтруем только изображения и видео
    files_data = []
    for att_data in attachments:
        if att_data['type'] in ['image', 'video']:
            files_data.append(att_data)
    
    if not files_data:
        await message.reply("❌ Поддерживаются только изображения и видео")
        return
    
    # Скачиваем файлы
    downloaded_files = []
    for file_data in files_data:
        file_id = file_data.get('file_id', str(message.id))
        file_path = await download_file(bot, file_id, 'file')
        if file_path:
            file_data['path'] = file_path
            downloaded_files.append(file_data)
    
    if not downloaded_files:
        await message.reply("❌ Ошибка при загрузке файлов")
        return
    
    # Сохраняем группу
    user_id = get_user_id(message)
    group = MediaGroup(user_id, downloaded_files)
    groups[group.id] = group
    
    # Сохраняем ID группы в контексте
    await context.state.set("group_id", group.id)
    
    # Запрашиваем выбор водяного знака
    await send_watermark_choice(message, group.id)

async def send_watermark_choice(message: Message, group_id: str):
    """Отправляет клавиатуру выбора водяного знака"""
    # Создаем inline клавиатуру
    keyboard = {
        "inline_keyboard": []
    }
    
    row = []
    for name, path in WATERMARKS.items():
        if path.exists():
            row.append({
                "text": f"🔹 {name.replace('_', ' ').title()}",
                "callback_data": f"wm_{name}_{group_id}"
            })
    
    # Разбиваем на строки по 2 кнопки
    for i in range(0, len(row), 2):
        keyboard["inline_keyboard"].append(row[i:i+2])
    
    if keyboard["inline_keyboard"]:
        await bot.send_message(
            chat_id=message.chat.id,
            text="🎨 Выберите водяной знак:",
            reply_markup=keyboard
        )
    else:
        await bot.send_message(
            chat_id=message.chat.id,
            text="❌ Водяные знаки не найдены! Добавьте PNG файлы в папку watermarks"
        )

async def send_position_choice(message: Message, group_id: str):
    """Отправляет клавиатуру выбора позиции"""
    keyboard = {
        "inline_keyboard": []
    }
    
    row = []
    for position in WatermarkPositions:
        row.append({
            "text": position.value,
            "callback_data": f"pos_{position.name}_{group_id}"
        })
    
    # Разбиваем на строки по 2 кнопки
    for i in range(0, len(row), 2):
        keyboard["inline_keyboard"].append(row[i:i+2])
    
    await bot.send_message(
        chat_id=message.chat.id,
        text="📍 Выберите расположение водяного знака:",
        reply_markup=keyboard
    )

# Обработчик callback запросов
@dp.message_callback()
async def handle_callback(callback: Callback, context: Context):
    """Обработчик callback запросов"""
    if not callback.data:
        return
    
    data_parts = callback.data.split('_')
    
    if data_parts[0] == 'wm' and len(data_parts) >= 3:
        # Выбор водяного знака
        watermark_name = data_parts[1]
        group_id = data_parts[2]
        
        group = groups.get(group_id)
        if not group:
            await callback.answer("Группа не найдена", show_alert=True)
            return
        
        # Проверяем, что пользователь тот же
        user_id = getattr(callback.from_user, 'user_id', getattr(callback.from_user, 'id', 0))
        if group.user_id != user_id:
            await callback.answer("Это не ваша сессия", show_alert=True)
            return
        
        group.watermark = watermark_name
        
        # Отвечаем на callback
        await callback.answer()
        
        # Отправляем выбор позиции
        await send_position_choice(callback.message, group_id)
        
    elif data_parts[0] == 'pos' and len(data_parts) >= 3:
        # Выбор позиции
        position_name = data_parts[1]
        group_id = data_parts[2]
        
        group = groups.get(group_id)
        if not group:
            await callback.answer("Группа не найдена", show_alert=True)
            return
        
        # Проверяем, что пользователь тот же
        user_id = getattr(callback.from_user, 'user_id', getattr(callback.from_user, 'id', 0))
        if group.user_id != user_id:
            await callback.answer("Это не ваша сессия", show_alert=True)
            return
        
        position = WatermarkPositions[position_name]
        group.position = position
        
        # Отвечаем на callback
        await callback.answer()
        
        # Редактируем сообщение
        await callback.message.edit_text("⏳ Обработка файлов... Это может занять несколько секунд.")
        
        # Обрабатываем файлы
        asyncio.create_task(process_media_group(group, callback.message.chat.id))

async def process_media_group(group: MediaGroup, chat_id: int):
    """Обрабатывает группу файлов"""
    watermark_path = WATERMARKS.get(group.watermark)
    if not watermark_path or not watermark_path.exists():
        await bot.send_message(chat_id, "❌ Водяной знак не найден")
        return
    
    processed = 0
    failed = 0
    
    for file_data in group.files:
        try:
            await bot.send_action(chat_id, SenderAction.UPLOAD_PHOTO)
            
            if file_data['type'] == 'image':
                output_path = add_watermark_to_image(file_data['path'], watermark_path, group.position)
                if output_path:
                    await send_file(chat_id, output_path, 'image')
                    processed += 1
                else:
                    failed += 1
                    
            elif file_data['type'] == 'video':
                if MOVIEPY_AVAILABLE:
                    output_path = add_watermark_to_video(file_data['path'], watermark_path, group.position)
                    if output_path:
                        await send_file(chat_id, output_path, 'video')
                        processed += 1
                    else:
                        failed += 1
                else:
                    await bot.send_message(chat_id, "⚠️ Обработка видео временно недоступна")
                    failed += 1
            
            # Удаляем временные файлы
            if file_data['path'].exists():
                file_data['path'].unlink()
                
        except Exception as e:
            logger.error(f"Processing error: {e}")
            failed += 1
            await bot.send_message(chat_id, f"❌ Ошибка при обработке: {str(e)[:100]}")
    
    # Отправляем итоговое сообщение
    result_msg = f"✅ Готово! Обработано: {processed} файлов"
    if failed > 0:
        result_msg += f"\n❌ Ошибок: {failed}"
    
    await bot.send_message(chat_id, result_msg)
    
    # Удаляем группу
    groups.pop(group.id, None)

async def send_file(chat_id: int, file_path: Path, file_type: str):
    """Отправляет файл пользователю"""
    try:
        # Получаем URL для загрузки
        upload_data = await bot.get_upload_url(UploadType.INPUT_MEDIA)
        
        # Загружаем файл
        with open(file_path, 'rb') as f:
            async with bot._session.put(upload_data.url, data=f) as response:
                if response.status == 200:
                    result = await response.json()
                    
                    # Создаем InputMedia для отправки
                    input_media = InputMedia(
                        file_id=result.get('fileId', result.get('id')),
                        mime_type='image/png' if file_type == 'image' else 'video/mp4',
                        file_name=file_path.name
                    )
                    
                    await bot.send_message(
                        chat_id=chat_id,
                        text="🖼️ Ваш файл с водяным знаком:",
                        attachments=[input_media]
                    )
        
        # Удаляем временный файл
        if file_path.exists():
            file_path.unlink()
            
    except Exception as e:
        logger.error(f"Error sending file: {e}")
        await bot.send_message(chat_id, f"❌ Ошибка при отправке файла: {str(e)[:100]}")

if __name__ == "__main__":
    # Проверяем наличие водяных знаков
    logger.info("=" * 50)
    logger.info("Starting Watermark Bot")
    logger.info(f"Watermarks found: {len(WATERMARKS)}")
    for name in WATERMARKS.keys():
        logger.info(f"  • {name}")
    
    if not MOVIEPY_AVAILABLE:
        logger.warning("Video processing disabled. Install moviepy for video support.")
    else:
        logger.info("Video processing enabled")
    
    logger.info(f"Max file size: {Config.MAX_FILE_SIZE_MB} MB")
    logger.info(f"Temp directory: {Config.TEMP_DIR}")
    logger.info("=" * 50)
    
    # Запускаем бота
    asyncio.run(dp.start_polling(bot))