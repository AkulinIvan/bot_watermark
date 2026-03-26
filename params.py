# Файл конфигурации бота для наложения водяных знаков

class Parameters:
    # Токен бота
    bot_token = "f9LHodD0cOIkPDgs3Cvmj72Y4vJHMpceEqfqDNAmIDGiUb2kFmjhfqvxG7HVTtRI8B6y4BUsrXBY-QsVPDrT"
    
    # Администраторы бота
    admin = []
    
    # Директория для хранения данных
    dataDir = "data/"
    
    # Водяные знаки
    watermark = [
        {
            "text": "Край высокой культуры (красный)",
            "path": "kvk_red.png",
            "callback_data": "GPRM",
            "active": True,
            "height": 200,  # Высота водяного знака в пикселях
        },
        {
            "text": "Край высокой культуры (белый)",
            "path": "kvk_white.png",
            "callback_data": "KGBM",
            "active": True,
            "height": 200,  # Высота водяного знака в пикселях
        },
        # Пример высокого водяного знака
        # {
        #     "text": "Вертикальный логотип",
        #     "path": "vertical_logo.png",
        #     "callback_data": "VERTICAL",
        #     "active": True,
        #     "height": 170,  # Меньшая высота для вертикальных логотипов
        # },
    ]
    
    # Позиции водяного знака (инлайн кнопки)
    inline = [
        [
            {
                "text": '↖️ Левый верхний',
                "callback_data": "LEFT+UP"
            }
        ],
        [
            {
                "text": '↙️ Левый нижний',
                "callback_data": "LEFT+DOWN"
            }
        ],
    ]
    
    # Размер водяного знака (устарело, теперь используется height в каждом водяном знаке)
    watermark_size_percent = 30  # Можете удалить или оставить для обратной совместимости
    
    # Хостнейм для веб-хуков
    hostname = "kvkwm.a124.ru"
    
    # Директория для веб-файлов
    webDir = ""
    
    # Отступы для водяного знака
    margin = {
        "left": 0,        # % от ширины
        "right": 0,       # % от ширины
        "top": 20,        # % от высоты
        "bottom": 20,     # % от высоты
        "min_left": 0,    # минимальный отступ в px
        "min_right": 0,   # минимальный отступ в px
        "min_top": 0,     # минимальный отступ в px
        "min_bottom": 0,  # минимальный отступ в px
    }
    
    # Размеры выходного изображения
    size = {
        "width": 1280,
        "height": 1280,
    }
    
    # Настройки обрезки
    square = True                    # Обрезать до квадрата
    vertical_square = "top"          # Для вертикальных фото: "top" или "center"
    horisontal_square = "center"     # Для горизонтальных фото: "center" или "top"
    
    # Директория для изображений (водяных знаков)
    imageDir = "images/"
    
    # Дополнительные настройки
    max_file_size_mb = 20
    max_image_size = 1920

# Создаем экземпляр для удобного импорта
config = Parameters()